"""Phase 7 read models: every payload names its run, drill-downs tie to the run totals."""

from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import api.main
from datagen.config import load_config
from db.close import close_period
from db.store import Connection

OPENING = load_config().targets["targets"]["opening_balance_sheet"]["date"]


@pytest.fixture(scope="module")
def client(seeded_db: Connection) -> Iterator[TestClient]:
    close_period(seeded_db, OPENING)
    row = seeded_db.execute("SELECT path FROM duckdb_databases() WHERE NOT internal").fetchone()
    assert row is not None
    mp = pytest.MonkeyPatch()
    mp.setattr(api.main, "DB_PATH", Path(row[0]))
    yield TestClient(api.main.app, headers={"X-User": "viewer"})
    mp.undo()


ENDPOINTS = [
    "/portfolio/summary",
    "/merchants",
    "/capital/staging",
    "/receivables/matrix",
    "/counterparties",
    "/reports/movement",
    "/stress",
    "/monitoring",
    "/portfolio/ecl?exposure_class=capital",
]


@pytest.mark.parametrize("path", ENDPOINTS)
def test_every_payload_names_its_run(client: TestClient, path: str) -> None:
    r = client.get(path)
    assert r.status_code == 200, r.text
    run = r.json()["run"]
    assert run["run_id"].startswith("run-") and run["parameter_hash"] and run["snapshot_id"]


def test_default_run_is_the_latest_closing_run(client: TestClient) -> None:
    run = client.get("/portfolio/summary").json()["run"]
    assert run["opening_run_id"] and run["status"] == "succeeded"
    assert client.get(f"/portfolio/summary?run_id={run['run_id']}").json()["run"] == run


def test_overview_kpis_tie_to_the_reconciliation(client: TestClient) -> None:
    s = client.get("/portfolio/summary").json()
    rec = client.get("/reports/movement").json()["reconciliation"]
    assert s["kpis"]["pnl_charge_eur"] == pytest.approx(sum(r["pnl_charge_m"] for r in rec) * 1e6)
    ifrs9 = [c for c in s["by_class"] if c["basis"] == "IFRS 9"]
    assert s["kpis"]["total_allowance_eur"] == pytest.approx(sum(c["total_eur"] for c in ifrs9))


def test_drill_totals_match_the_class_row(client: TestClient) -> None:
    s = client.get("/portfolio/summary").json()
    cap = next(c for c in s["by_class"] if c["exposure_class"] == "capital")
    d = client.get("/portfolio/ecl?exposure_class=capital&limit=5").json()
    assert d["ecl_eur"] == pytest.approx(cap["ecl_eur"]) and d["count"] == cap["exposures"]
    assert all(r["merchant_id"] for r in d["rows"])


def test_merchant_waterfall_closes(client: TestClient) -> None:
    top = client.get("/merchants?limit=1").json()["top"][0]
    m = client.get(f"/merchants/{top['merchant_id']}").json()["liability"]
    cushions = m["payables_eur"] + m["deposit_eur"] + m["guarantees_lc_eur"] + m["withheld_eur"]
    assert m["nead_eur"] == pytest.approx(max(0.0, m["gead_eur"] - cushions), abs=0.01)
    assert client.get("/merchants/99999999").status_code == 404


def test_vintage_curves_never_fall(client: TestClient) -> None:
    v = client.get("/capital/staging").json()["vintages"]
    by: dict[str, list[float]] = {}
    for row in v:
        by.setdefault(row["vintage"], []).append(row["cumulative_loss_rate"])
    assert by and all(
        a <= b + 1e-12 for xs in by.values() for a, b in zip(xs, xs[1:], strict=False)
    )


def test_receivables_matrix_ties_to_the_class(client: TestClient) -> None:
    s = client.get("/portfolio/summary").json()
    trade = next(c for c in s["by_class"] if c["exposure_class"] == "trade_receivables")
    t = client.get("/receivables/matrix").json()["totals"]
    assert t["collective_ecl_eur"] + t["individual_ecl_eur"] == pytest.approx(trade["ecl_eur"])
    assert t["collective_balance_eur"] + t["individual_balance_eur"] == pytest.approx(
        trade["ead_eur"]
    )


def test_single_name_failure(client: TestClient) -> None:
    top = client.get("/merchants?limit=1").json()["top"][0]
    f = client.get(f"/stress/single-name/{top['merchant_id']}").json()
    assert f["loss_if_fails_eur"] == pytest.approx(f["downturn_lgd"] * f["nead_severe_eur"])
    assert f["loss_if_fails_eur"] > f["expected_loss_eur"]
