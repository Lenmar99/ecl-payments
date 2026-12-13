"""Phase 9 acceptance: roles, append-only audit log, exports, model documentation, and every
run reproducible from its ID."""

import io
from collections.abc import Iterator
from pathlib import Path

import openpyxl
import pytest
from fastapi.testclient import TestClient

import api.main
from datagen.config import load_config
from db.audit import audit, verify_chain
from db.close import close_period
from db.reproduce import reproduce_run
from db.store import Connection
from engine.roles import PermissionDenied, can, require

OPENING = load_config().targets["targets"]["opening_balance_sheet"]["date"]


@pytest.fixture(scope="module")
def runs(seeded_db: Connection) -> tuple[str, str]:
    return close_period(seeded_db, OPENING)


@pytest.fixture(scope="module")
def as_user(seeded_db: Connection, runs: tuple[str, str]) -> Iterator[object]:
    row = seeded_db.execute("SELECT path FROM duckdb_databases() WHERE NOT internal").fetchone()
    assert row is not None
    mp = pytest.MonkeyPatch()
    mp.setattr(api.main, "DB_PATH", Path(row[0]))

    def client(user: str | None) -> TestClient:
        return TestClient(api.main.app, headers={"X-User": user} if user else {})

    yield client
    mp.undo()


# ---------------------------------------------------------------- roles


def test_role_matrix() -> None:
    assert can("viewer", "read") and not can("viewer", "run") and not can("viewer", "export")
    assert can("analyst", "run") and can("analyst", "propose_overlay")
    assert not can("analyst", "approve_overlay") and not can("analyst", "approve_parameter_change")
    assert can("approver", "approve_overlay") and not can("approver", "propose_overlay")
    assert not can("approver", "run")
    with pytest.raises(PermissionDenied, match="may not run"):
        require("viewer", "viewer", "run")
    with pytest.raises(PermissionDenied, match="unknown"):
        require("ghost", None, "read")


def test_api_enforces_roles(as_user, runs: tuple[str, str]) -> None:  # type: ignore[no-untyped-def]
    _, closing = runs
    assert as_user(None).get("/portfolio/summary").status_code == 401
    assert as_user("ghost").get("/portfolio/summary").status_code == 401
    assert as_user("viewer").get("/portfolio/summary").status_code == 200
    assert as_user("viewer").post("/runs", json={}).status_code == 403
    assert as_user("viewer").get(f"/runs/{closing}/export").status_code == 403
    assert (
        as_user("credit_committee").post("/stress", json={"kind": "single_name"}).status_code == 403
    )
    overlay = {
        "exposure_class": "capital",
        "amount_eur": 1,
        "rationale": "r",
        "effective_date": "2026-06-30",
        "expiry_date": "2026-12-31",
    }
    assert as_user("credit_committee").post("/overlays", json=overlay).status_code == 403
    created = as_user("analyst_b").post("/overlays", json=overlay).json()
    assert created["owner"] == "analyst_b"
    oid = created["overlay_id"]
    assert as_user("analyst_b").post(f"/overlays/{oid}/approve").status_code == 403
    assert (
        as_user("chief_risk_officer").post(f"/overlays/{oid}/reject").json()["status"] == "rejected"
    )


def test_parameter_change_needs_a_second_person(as_user) -> None:  # type: ignore[no-untyped-def]
    weights = {"base": 0.45, "upside": 0.15, "downside": 0.30, "severe": 0.10}
    req = (
        as_user("analyst_a")
        .post("/parameters/requests", json={"new_version": "v1-gov", "weights": weights})
        .json()
    )
    assert req["status"] == "pending" and req["requested_by"] == "analyst_a"
    assert as_user("viewer").get("/scenarios?parameter_version=v1-gov").status_code == 404
    assert (
        as_user("analyst_a").post(f"/parameters/requests/{req['request_id']}/approve").status_code
        == 403
    )
    done = as_user("credit_committee").post(f"/parameters/requests/{req['request_id']}/approve")
    assert done.json()["status"] == "approved"
    view = as_user("viewer").get("/scenarios?parameter_version=v1-gov").json()
    assert view["weights"]["severe"] == 0.10
    again = as_user("credit_committee").post(f"/parameters/requests/{req['request_id']}/approve")
    assert again.status_code == 422  # already decided


# ---------------------------------------------------------------- audit log


def test_audit_chain_records_governance_actions(
    seeded_db: Connection, runs: tuple[str, str]
) -> None:
    intact, broken, n = verify_chain(seeded_db)
    assert intact and broken is None and n > 0
    actions = {r[0] for r in seeded_db.execute("SELECT DISTINCT action FROM audit_log").fetchall()}
    assert {"run.create", "overlay.propose", "overlay.approve"} <= actions


def test_audit_chain_detects_tampering(seeded_db: Connection, runs: tuple[str, str]) -> None:
    """Edit an event: the chain breaks at that event. Restoring it heals the chain."""
    event_id, user = seeded_db.execute(
        "SELECT event_id, user_name FROM audit_log ORDER BY event_id LIMIT 1 OFFSET 2"
    ).fetchone()
    seeded_db.execute(
        "UPDATE audit_log SET user_name = 'someone_else' WHERE event_id = ?", [event_id]
    )
    try:
        intact, broken, _ = verify_chain(seeded_db)
        assert not intact and broken == event_id
    finally:
        seeded_db.execute("UPDATE audit_log SET user_name = ? WHERE event_id = ?", [user, event_id])
    assert verify_chain(seeded_db)[0]


def test_audit_chain_detects_deletion(seeded_db: Connection, runs: tuple[str, str]) -> None:
    row = seeded_db.execute("SELECT * FROM audit_log ORDER BY event_id LIMIT 1 OFFSET 1").fetchone()
    assert row is not None
    seeded_db.execute("DELETE FROM audit_log WHERE event_id = ?", [row[0]])
    try:
        intact, broken, _ = verify_chain(seeded_db)
        assert not intact and broken is not None
    finally:
        seeded_db.execute(f"INSERT INTO audit_log VALUES ({', '.join('?' * len(row))})", list(row))
    assert verify_chain(seeded_db)[0]
    audit(seeded_db, "system", "test.append", "test", None)
    assert verify_chain(seeded_db)[0]


def test_audit_endpoint_reports_chain(as_user) -> None:  # type: ignore[no-untyped-def]
    body = as_user("internal_audit").get("/audit?limit=5").json()
    assert body["chain"]["intact"] and len(body["events"]) == 5


# ---------------------------------------------------------------- exports


def test_exports(as_user, seeded_db: Connection, runs: tuple[str, str]) -> None:  # type: ignore[no-untyped-def]
    _, closing = runs
    c = as_user("analyst_a")
    x = c.get(f"/runs/{closing}/export?format=xlsx")
    assert x.status_code == 200 and x.headers["content-type"].startswith(
        "application/vnd.openxmlformats"
    )
    wb = openpyxl.load_workbook(io.BytesIO(x.content))
    assert {"Lineage", "Summary", "Reconciliation", "Movement", "Parameters"} <= set(wb.sheetnames)
    lineage = {r[0]: r[1] for r in wb["Lineage"].iter_rows(min_row=2, values_only=True)}
    assert lineage["run_id"] == closing and lineage["parameter_hash"]
    p = c.get(f"/runs/{closing}/export?format=pdf")
    assert p.content[:5] == b"%PDF-"
    csv = c.get(f"/runs/{closing}/export?format=csv&table=reconciliation")
    assert csv.text.startswith(f"# run {closing}") and "difference_cents" in csv.text
    assert c.get(f"/runs/{closing}/export?format=csv&table=nope").status_code == 422
    assert c.get("/runs/run-nope/export").status_code == 404
    exports = seeded_db.execute(
        "SELECT count(*) FROM audit_log WHERE action = 'export' AND entity_id = ?", [closing]
    ).fetchone()
    assert exports == (3,)


# ---------------------------------------------------------------- documentation


def test_model_documentation(as_user, runs: tuple[str, str]) -> None:  # type: ignore[no-untyped-def]
    body = as_user("viewer").get(f"/docs/model?run_id={runs[1]}").json()
    assert body["markdown"].startswith("# Hybrid expected credit loss model")
    names = {p["name"] for p in body["parameters"]}
    assert {"scenario_weights", "pd_grade_table", "own_funds_eur"} <= names


# ---------------------------------------------------------------- reproducibility


def test_every_run_reproducible_from_its_id(seeded_db: Connection, runs: tuple[str, str]) -> None:
    """Phase 9 acceptance: opening and closing runs reproduce row for row."""
    for run_id in runs:
        rep = reproduce_run(seeded_db, run_id)
        assert rep.reproducible and rep.identical, (run_id, rep.differences[:3])
        assert rep.rows_compared > 0


def test_reproduction_refuses_changed_data(seeded_db: Connection, runs: tuple[str, str]) -> None:
    opening, _ = runs
    mid, rating = seeded_db.execute(
        "SELECT merchant_id, internal_rating FROM merchants LIMIT 1"
    ).fetchone()
    seeded_db.execute(
        "UPDATE merchants SET internal_rating = ? WHERE merchant_id = ?",
        [10 if rating != 10 else 9, mid],
    )
    try:
        rep = reproduce_run(seeded_db, opening)
        assert not rep.reproducible and not rep.identical
        assert [c["check"] for c in rep.checks if not c["passed"]] == ["data snapshot unchanged"]
    finally:
        seeded_db.execute(
            "UPDATE merchants SET internal_rating = ? WHERE merchant_id = ?", [rating, mid]
        )


def test_reproduce_endpoint(as_user, runs: tuple[str, str]) -> None:  # type: ignore[no-untyped-def]
    opening, _ = runs
    assert as_user("viewer").post(f"/runs/{opening}/reproduce").status_code == 403
    body = as_user("analyst_a").post(f"/runs/{opening}/reproduce").json()
    assert body["identical"] and body["reproducible"]
