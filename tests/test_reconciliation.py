"""Phase 6 acceptance: allowance movement and the P&L identity on the seeded book.

charge = write-offs + closing - opening - recoveries, to zero difference, per class;
a break blocks the run."""

from datetime import date

import pytest

import db.reconciliation as rec
from datagen.config import load_config
from db.close import close_period
from db.parameters import derive_version
from db.runner import IFRS9_CLASSES, execute_run
from db.store import Connection
from engine.movement import ReconciliationError

OPENING = load_config().targets["targets"]["opening_balance_sheet"]


@pytest.fixture(scope="module")
def closed(seeded_db: Connection) -> tuple[str, str]:
    return close_period(seeded_db, OPENING["date"])


def test_identity_holds_to_zero_difference_for_every_class(
    seeded_db: Connection, closed: tuple[str, str]
) -> None:
    _, closing = closed
    rows = seeded_db.execute(
        "SELECT exposure_class, difference_cents, status, pnl_charge_cents, "
        "write_offs_cents + closing_cents - opening_cents - recoveries_cents "
        "FROM reconciliations WHERE closing_run_id = ?",
        [closing],
    ).fetchall()
    assert {r[0] for r in rows} == set(IFRS9_CLASSES)
    for cls, diff, status, charge, identity in rows:
        assert (diff, status) == (0, "reconciled"), cls
        assert charge == identity, cls
    status = seeded_db.execute("SELECT status FROM runs WHERE run_id = ?", [closing]).fetchone()
    assert status == ("succeeded",)


def test_rollforward_closes_on_the_stored_runs(
    seeded_db: Connection, closed: tuple[str, str]
) -> None:
    opening, closing = closed
    moved = dict(
        seeded_db.execute(
            "SELECT exposure_class, sum(allowance_cents) FROM allowance_movements "
            "WHERE closing_run_id = ? AND line NOT IN ('opening', 'closing') GROUP BY 1",
            [closing],
        ).fetchall()
    )
    open_t = rec.allowance_totals(seeded_db, opening, IFRS9_CLASSES)
    close_t = rec.allowance_totals(seeded_db, closing, IFRS9_CLASSES)
    for cls in IFRS9_CLASSES:
        assert open_t.get(cls, 0) + moved.get(cls, 0) == close_t.get(cls, 0), cls


def test_transfers_net_to_zero_but_move_between_stages(
    seeded_db: Connection, closed: tuple[str, str]
) -> None:
    _, closing = closed
    by_stage = dict(
        seeded_db.execute(
            "SELECT stage, sum(allowance_cents) FROM allowance_movements WHERE closing_run_id = ? "
            "AND exposure_class = 'capital' AND line = 'transfers_between_stages' GROUP BY 1",
            [closing],
        ).fetchall()
    )
    assert sum(by_stage.values()) == 0
    assert by_stage["1"] < 0 < by_stage["3"]


def test_write_offs_tie_to_the_ledger(seeded_db: Connection, closed: tuple[str, str]) -> None:
    """H1 2026 trade write-offs = 15.385m (reported); utilised + excess = the ledger."""
    _, closing = closed
    row = seeded_db.execute(
        "SELECT write_offs_cents FROM reconciliations WHERE closing_run_id = ? "
        "AND exposure_class = 'trade_receivables'",
        [closing],
    ).fetchone()
    assert row == (1_538_500_000,)
    utilised, excess = seeded_db.execute(
        "SELECT -sum(allowance_cents) FILTER (WHERE line = 'write_offs_utilised'), "
        "sum(pnl_cents) FILTER (WHERE line = 'write_offs_in_excess_of_allowance') "
        "FROM allowance_movements WHERE closing_run_id = ? "
        "AND exposure_class = 'trade_receivables'",
        [closing],
    ).fetchone()
    assert utilised + excess == 1_538_500_000


def test_opening_run_values_the_opening_balance_sheet(
    seeded_db: Connection, closed: tuple[str, str]
) -> None:
    opening, _ = closed
    ead = dict(
        seeded_db.execute(
            "SELECT exposure_class, sum(ead_cents) FROM run_results WHERE run_id = ? "
            "AND scenario = 'weighted' GROUP BY 1",
            [opening],
        ).fetchall()
    )
    assert ead["trade_receivables"] == round(OPENING["trade_receivables_eur"] * 100)
    cash = OPENING["cash_central_banks_eur"] + OPENING["cash_commercial_banks_eur"]
    assert ead["cash_at_banks"] == round(cash * 100)
    assert "merchant_liability_economic" not in ead  # economic view: no daily data yet


def test_overlay_release_and_addition_reported(
    seeded_db: Connection, closed: tuple[str, str]
) -> None:
    """Legacy-accounts overlay (2.0m) was active at opening and expired; top-50 (1.5m) is new."""
    _, closing = closed
    row = seeded_db.execute(
        "SELECT sum(allowance_cents) FROM allowance_movements WHERE closing_run_id = ? "
        "AND exposure_class = 'trade_receivables' AND line = 'overlays'",
        [closing],
    ).fetchone()
    assert row == (150_000_000 - 200_000_000,)


def test_a_break_blocks_the_run(
    seeded_db: Connection, closed: tuple[str, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Drop one write-off from the ledger totals: the identity breaks and the run is blocked."""
    opening, _ = closed
    real = rec.ledger_totals

    def short_ledger(con: Connection, after: date, until: date, classes):  # type: ignore[no-untyped-def]
        wo, recov = real(con, after, until, classes)
        wo["capital"] -= 1
        return wo, recov

    monkeypatch.setattr(rec, "ledger_totals", short_ledger)
    with pytest.raises(ReconciliationError, match="blocked"):
        execute_run(seeded_db, opening_run_id=opening)
    run_id, status = seeded_db.execute(
        "SELECT run_id, status FROM runs ORDER BY created_at DESC LIMIT 1"
    ).fetchone()
    assert status == "blocked"
    broken = seeded_db.execute(
        "SELECT exposure_class, difference_cents FROM reconciliations "
        "WHERE closing_run_id = ? AND status = 'broken'",
        [run_id],
    ).fetchall()
    assert broken == [("capital", 1)]


def test_parameter_change_is_split_out_as_model_change(
    seeded_db: Connection, closed: tuple[str, str]
) -> None:
    """Closing on a new parameter version: a bridge valuation isolates 'model and scenario
    changes', and the identity still holds."""
    opening, _ = closed
    derive_version(
        seeded_db,
        "v1",
        "v1-close-test",
        {"scenario_weights": {"base": 0.4, "upside": 0.1, "downside": 0.3, "severe": 0.2}},
        user="analyst_a",
        approver="credit_committee",
    )
    closing = execute_run(seeded_db, "v1-close-test", opening_run_id=opening)
    model = seeded_db.execute(
        "SELECT sum(allowance_cents) FROM allowance_movements WHERE closing_run_id = ? "
        "AND line = 'model_and_scenario_changes'",
        [closing],
    ).fetchone()
    assert model is not None and model[0] > 0
    statuses = seeded_db.execute(
        "SELECT DISTINCT status FROM reconciliations WHERE closing_run_id = ?", [closing]
    ).fetchall()
    assert statuses == [("reconciled",)]
