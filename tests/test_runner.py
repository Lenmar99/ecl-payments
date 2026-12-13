"""Phase 2 integration: runs on the seeded portfolio are stored, immutable and reproducible."""

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import api.main
from db.runner import RUN_CLASSES, execute_run, load_params
from db.store import Connection


@pytest.fixture(scope="module")
def run_id(seeded_db: Connection) -> str:
    """One run shared by the read-only checks below."""
    return execute_run(seeded_db)


def _results(con: Connection, run_id: str) -> list[tuple[object, ...]]:
    return con.execute(
        "SELECT exposure_class, exposure_id, scenario, stage, pd, lgd, ead_cents, ecl_cents "
        "FROM run_results WHERE run_id = ? ORDER BY ALL",
        [run_id],
    ).fetchall()


def test_run_is_stored_with_lineage(seeded_db: Connection, run_id: str) -> None:
    row = seeded_db.execute(
        "SELECT status, parameter_version, parameter_hash, snapshot_id FROM runs WHERE run_id = ?",
        [run_id],
    ).fetchone()
    assert row is not None
    status, version, phash, snapshot = row
    assert status == "succeeded" and version == "v1"
    assert phash == load_params(seeded_db, "v1").hash()
    assert snapshot == seeded_db.execute("SELECT snapshot_id FROM data_snapshots").fetchone()[0]
    classes = {r[0] for r in _results(seeded_db, run_id)}
    assert classes == set(RUN_CLASSES)


def test_rerun_creates_new_run_with_identical_results(seeded_db: Connection) -> None:
    a, b = execute_run(seeded_db), execute_run(seeded_db)
    assert a != b
    assert _results(seeded_db, a) == _results(seeded_db, b)


def test_every_exposure_has_four_scenarios_and_a_weighted_row(
    seeded_db: Connection, run_id: str
) -> None:
    bad = seeded_db.execute(
        "SELECT exposure_class, exposure_id FROM run_results WHERE run_id = ? "
        "GROUP BY ALL HAVING count(*) <> 5",
        [run_id],
    ).fetchall()
    assert bad == []


def test_ead_ties_to_the_balance_sheet(seeded_db: Connection, run_id: str) -> None:
    ead = dict(
        seeded_db.execute(
            "SELECT exposure_class, sum(ead_cents) FROM run_results "
            "WHERE run_id = ? AND scenario = 'weighted' GROUP BY 1",
            [run_id],
        ).fetchall()
    )
    assert ead["trade_receivables"] == 24_557_300_000
    assert ead["cash_at_banks"] == 910_630_500_000 + 328_650_700_000


def test_ecl_ordering_across_scenarios(seeded_db: Connection, run_id: str) -> None:
    """Adverse scenarios never produce lower ECL than base on these classes."""
    totals = dict(
        seeded_db.execute(
            "SELECT scenario, sum(ecl_cents) FROM run_results WHERE run_id = ? GROUP BY 1",
            [run_id],
        ).fetchall()
    )
    assert totals["upside"] <= totals["base"] <= totals["downside"] <= totals["severe"]


def test_api_create_and_get_run(seeded_db: Connection, monkeypatch: pytest.MonkeyPatch) -> None:
    row = seeded_db.execute("SELECT path FROM duckdb_databases() WHERE NOT internal").fetchone()
    assert row is not None
    monkeypatch.setattr(api.main, "DB_PATH", Path(row[0]))
    client = TestClient(api.main.app, headers={"X-User": "analyst_a"})
    r = client.post("/runs", json={"parameter_version": "v1"})
    assert r.status_code == 201, r.text
    run = r.json()
    assert {c["exposure_class"] for c in run["by_class"]} == set(RUN_CLASSES)
    assert client.get(f"/runs/{run['run_id']}").json() == run
    assert client.get("/runs/nope").status_code == 404


def test_capital_staging_on_the_seeded_book(seeded_db: Connection, run_id: str) -> None:
    """Phase 3: designed behaviours land in stages 2 and 3, and coverage rises with stage."""
    rows = seeded_db.execute(
        "SELECT stage, count(*), sum(ecl_cents) / sum(ead_cents) FROM run_results "
        "WHERE run_id = ? AND exposure_class = 'capital' AND scenario = 'weighted' "
        "GROUP BY 1 ORDER BY 1",
        [run_id],
    ).fetchall()
    stages = {s: (n, cov) for s, n, cov in rows}
    assert set(stages) == {1, 2, 3}
    assert sum(n for n, _ in stages.values()) == 20_000
    # generator: 2.5% stop paying for 30-89 days and 8% + 4% slow down -> stage 2;
    # 1.5% stop for 90+ days -> stage 3
    assert 0.12 <= stages[2][0] / 20_000 <= 0.30
    assert 0.015 <= stages[3][0] / 20_000 <= 0.03
    assert stages[1][1] < stages[2][1] < stages[3][1]


def test_capital_ead_ties_to_the_outstanding_book(seeded_db: Connection, run_id: str) -> None:
    ead = seeded_db.execute(
        "SELECT sum(ead_cents) FROM run_results WHERE run_id = ? "
        "AND exposure_class = 'capital' AND scenario = 'weighted'",
        [run_id],
    ).fetchone()
    stored = seeded_db.execute(
        "SELECT sum(a.amount_cents + a.fee_cents) - (SELECT sum(r.collected_cents) "
        "FROM capital_repayments r JOIN capital_advances b USING (advance_id) "
        "WHERE b.status = 'active') FROM capital_advances a WHERE a.status = 'active'"
    ).fetchone()
    assert ead is not None and stored is not None
    assert ead[0] == stored[0]


def test_merchant_liability_on_the_seeded_book(seeded_db: Connection, run_id: str) -> None:
    """Phase 4: waterfall closes, travel carries far more net exposure per euro of volume
    than in-store food and beverage, and IAS 37 provisions only where an outflow is probable."""
    bad = seeded_db.execute(
        "SELECT count(*) FROM merchant_liability_results WHERE run_id = ? AND nead_cents <> "
        "greatest(0, gead_cents - payables_cents - deposit_cents - guarantees_lc_cents "
        "- withheld_cents)",
        [run_id],
    ).fetchone()
    assert bad == (0,)
    per_volume = dict(
        seeded_db.execute(
            "SELECT m.merchant_category, sum(r.nead_cents) / sum(v.vol) FROM "
            "merchant_liability_results r JOIN merchants m USING (merchant_id) JOIN "
            "(SELECT merchant_id, sum(volume_cents) AS vol FROM merchant_daily GROUP BY 1) v "
            "USING (merchant_id) WHERE r.run_id = ? GROUP BY 1",
            [run_id],
        ).fetchall()
    )
    assert per_volume["travel_airlines"] > 20 * max(per_volume["food_beverage"], 1e-9)
    provisions = seeded_db.execute(
        "SELECT count(*) FILTER (WHERE ias37_provision_cents > 0 AND NOT probable_outflow), "
        "count(*) FILTER (WHERE probable_outflow) FROM merchant_liability_results "
        "WHERE run_id = ?",
        [run_id],
    ).fetchone()
    assert provisions is not None and provisions[0] == 0 and provisions[1] > 0
    gead_by_method = seeded_db.execute(
        "SELECT count(*) FROM merchant_liability_methods WHERE run_id = ? "
        "AND payment_method = 'bank_transfer' AND undelivered_cents + chargebacks_cents "
        "+ refunds_cents <> 0",
        [run_id],
    ).fetchone()
    assert gead_by_method == (0,)


def test_economic_view_kept_out_of_ifrs9_classes() -> None:
    from db.runner import IFRS9_CLASSES

    assert "merchant_liability_economic" not in IFRS9_CLASSES
    assert len(IFRS9_CLASSES) == len(RUN_CLASSES) - 1


def test_seeded_overlays_applied_and_reported_separately(
    seeded_db: Connection, run_id: str
) -> None:
    """Approved, in-date overlays apply; the expired (30 June) and proposed ones do not."""
    applied = seeded_db.execute(
        "SELECT o.segment FROM run_overlays r JOIN overlays o USING (overlay_id) "
        "WHERE r.run_id = ? ORDER BY 1",
        [run_id],
    ).fetchall()
    assert [a[0] for a in applied] == [
        "new_products_agentic_commerce",
        "prepaid_subscriptions_fast_growth",
        "top_50_names",
    ]
    from db.runner import run_summary

    s = run_summary(seeded_db, run_id).set_index("exposure_class")
    assert s.loc["trade_receivables", "overlay_eur"] == 1_500_000
    assert (s["total_eur"] - s["ecl_eur"] - s["overlay_eur"]).abs().max() < 1e-6
    # each seeded overlay has its own propose event (other tests may add more overlays)
    unlogged = seeded_db.execute(
        "SELECT o.overlay_id FROM overlays o WHERE o.overlay_id <= 5 AND NOT EXISTS (SELECT 1 "
        "FROM audit_log a WHERE a.action = 'overlay.propose' AND a.entity_id = "
        "CAST(o.overlay_id AS VARCHAR))"
    ).fetchall()
    assert unlogged == []
    statuses = dict(seeded_db.execute("SELECT segment, status FROM overlays").fetchall())
    assert statuses["legacy_unclosed_accounts"] == "expired"
    assert statuses["new_card_programs"] == "proposed"


def test_moving_weight_to_severe_raises_portfolio_ecl(seeded_db: Connection, run_id: str) -> None:
    """Phase 5 acceptance on the seeded book: a new approved parameter version with more
    severe weight gives higher ECL in every class; the stored preview agrees."""
    from db.parameters import derive_version
    from db.runner import reweighted_summary, run_summary

    weights = {"base": 0.40, "upside": 0.10, "downside": 0.30, "severe": 0.20}
    preview = reweighted_summary(seeded_db, run_id, weights).set_index("exposure_class")
    derive_version(
        seeded_db,
        "v1",
        "v1-severe",
        {"scenario_weights": weights},
        user="analyst_a",
        approver="credit_committee",
    )
    heavy = execute_run(seeded_db, "v1-severe")
    a = run_summary(seeded_db, run_id).set_index("exposure_class")
    b = run_summary(seeded_db, heavy).set_index("exposure_class")
    assert (b["ecl_eur"] >= a["ecl_eur"]).all()
    assert b["ecl_eur"].sum() > a["ecl_eur"].sum()
    # preview from stored per-scenario ECL matches the real rerun to within rounding
    diff = (preview["reweighted_ecl_eur"] - b["ecl_eur"].reindex(preview.index)).abs()
    tolerance = b["exposures"].reindex(preview.index) / 100  # one cent per exposure
    assert (diff <= tolerance).all(), diff
    hashes = seeded_db.execute(
        "SELECT count(DISTINCT parameter_hash) FROM runs WHERE run_id IN (?, ?)", [run_id, heavy]
    ).fetchone()
    assert hashes == (2,)


def test_api_scenarios_and_overlays(
    seeded_db: Connection, run_id: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    row = seeded_db.execute("SELECT path FROM duckdb_databases() WHERE NOT internal").fetchone()
    assert row is not None
    monkeypatch.setattr(api.main, "DB_PATH", Path(row[0]))
    analyst = TestClient(api.main.app, headers={"X-User": "analyst_a"})
    approver = TestClient(api.main.app, headers={"X-User": "credit_committee"})
    client = analyst
    assert client.get("/scenarios").json()["weights"]["severe"] == 0.05
    preview = client.post(
        f"/runs/{run_id}/reweight",
        json={"base": 0.4, "upside": 0.1, "downside": 0.3, "severe": 0.2},
    )
    assert preview.status_code == 200
    assert all(r["change_eur"] >= 0 for r in preview.json())
    bad = client.post(
        f"/runs/{run_id}/reweight",
        json={"base": 0.5, "upside": 0.1, "downside": 0.3, "severe": 0.2},
    )
    assert bad.status_code == 422
    created = analyst.post(
        "/overlays",
        json={
            "exposure_class": "capital",
            "amount_eur": 1000,
            "rationale": "test",
            "effective_date": "2026-06-30",
            "expiry_date": "2026-12-31",
        },
    ).json()
    assert created["owner"] == "analyst_a"  # the caller owns the overlay
    own = analyst.post(f"/overlays/{created['overlay_id']}/approve")
    assert own.status_code == 403  # analysts cannot approve
    ok = approver.post(f"/overlays/{created['overlay_id']}/approve")
    assert ok.json()["status"] == "approved"


def test_us_gaap_basis_stored_and_compared(seeded_db: Connection, run_id: str) -> None:
    """US GAAP rows exist for every allowance class; every IFRS 9 stage 1 advance carries at
    least its IFRS 9 amount (lifetime, not 12 months) and stage 3 the same; cancellable offers
    carry none; carried-over classes match IFRS 9 to the cent; the comparison view adds up.
    (Stage 2 can fall: the forecast PD reverts to the long-run PD after the forecast period.)"""
    from db.views import us_gaap_comparison

    by = {
        (str(b), str(c)): int(v)
        for b, c, v in seeded_db.execute(
            "SELECT 'ifrs9', exposure_class, sum(ecl_cents) FROM run_results WHERE run_id = ? "
            "AND scenario = 'weighted' GROUP BY 2 UNION ALL "
            "SELECT 'us_gaap', exposure_class, sum(ecl_cents) FROM run_results_us_gaap "
            "WHERE run_id = ? AND scenario = 'weighted' GROUP BY 2",
            [run_id, run_id],
        ).fetchall()
    }
    assert {c for b, c in by if b == "us_gaap"} == set(RUN_CLASSES) - {
        "merchant_liability_economic"
    }
    lower = seeded_db.execute(
        "SELECT i.stage, count(*) FILTER (WHERE g.ecl_cents < i.ecl_cents), "
        "count(*) FILTER (WHERE g.ecl_cents <> i.ecl_cents) FROM run_results i "
        "JOIN run_results_us_gaap g USING (run_id, exposure_class, exposure_id, scenario) "
        "WHERE i.run_id = ? AND i.exposure_class = 'capital' AND i.scenario = 'weighted' "
        "GROUP BY 1",
        [run_id],
    ).fetchall()
    for stage, below, differs in lower:
        if stage == 1:
            assert below == 0
        if stage == 3:
            assert differs == 0
    assert (
        by[("us_gaap", "issuing_negative_balances")] >= by[("ifrs9", "issuing_negative_balances")]
    )
    assert by[("us_gaap", "undrawn_capital_offers")] == 0
    for cls in ("trade_receivables", "settlement_receivables_fi", "negative_balances_merchant"):
        assert by[("us_gaap", cls)] == by[("ifrs9", cls)], cls
    view = us_gaap_comparison(seeded_db, run_id)
    assert view["available"]
    diff = sum(r["difference_eur"] for r in view["by_class"])
    assert abs(view["totals"]["difference_eur"] - diff) < 0.01
    assert view["liability"]["asc450_accrual_eur"] <= view["liability"]["ias37_provision_eur"]


def test_summary_and_drill_on_either_basis(seeded_db: Connection, run_id: str) -> None:
    """The home screen switches basis: US GAAP totals match the comparison view, stages
    disappear, the economic class is the same on both, and an unknown basis is refused."""
    from db.views import portfolio_ecl, portfolio_summary, us_gaap_comparison

    ifrs = portfolio_summary(seeded_db, run_id)
    gaap = portfolio_summary(seeded_db, run_id, "us_gaap")
    cmp = us_gaap_comparison(seeded_db, run_id)["totals"]
    assert abs(ifrs["kpis"]["total_allowance_eur"] - cmp["ifrs9_eur"]) < 0.01
    assert abs(gaap["kpis"]["total_allowance_eur"] - cmp["us_gaap_eur"]) < 0.01
    assert gaap["kpis"]["stage2_share_capital"] is None
    assert {r["basis"] for r in gaap["by_class"]} == {"US GAAP", "economic"}
    econ = [
        [r["total_eur"] for r in s["by_class"] if r["basis"] == "economic"] for s in (ifrs, gaap)
    ]
    assert econ[0] == econ[1]
    offers = portfolio_ecl(seeded_db, run_id, "undrawn_capital_offers", basis="us_gaap")
    assert offers["ecl_eur"] == 0
    with pytest.raises(ValueError):
        portfolio_summary(seeded_db, run_id, "gaap")
