"""Golden tests: allowance movement and the P&L identity (cents, one class).

Opening (EUR-cents): A stage 1 100, B stage 1 50, C stage 2 80, D stage 1 30   = 260
Closing:             A stage 1 120, B stage 2 200, E stage 1 40, overlay 25     = 385
C written off for 1,000; F (never in the opening position) written off for 70; recovery 10.

originations         E                              +40
derecognitions       D                              -30
transfers            B: stage 1 -50, stage 2 +50     0
remeasurement        A +20, B +150                 +170
overlays                                            +25
write-offs utilised  C                              -80   (allowance only)
excess over allowance C: 1,000 - 80 = 920; F: 70   +990   (P&L only)
recoveries                                          -10   (P&L only)

Roll-forward: 260 + 40 - 30 + 0 + 170 + 25 - 80 = 385 = closing
P&L charge:   40 - 30 + 170 + 25 + 990 - 10 = 1,185
Identity:     write-offs 1,070 + closing 385 - opening 260 - recoveries 10 = 1,185
"""

import pytest

from engine.movement import (
    Position,
    ReconciliationError,
    WriteOff,
    allowance_movement,
    assert_reconciled,
    reconcile,
)

K = "capital"
OPENING = [
    Position(K, 1, 1, 100),
    Position(K, 2, 1, 50),
    Position(K, 3, 2, 80),
    Position(K, 4, 1, 30),
]
CLOSING = [Position(K, 1, 1, 120), Position(K, 2, 2, 200), Position(K, 5, 1, 40)]
WRITE_OFFS = [WriteOff(K, 3, 1_000, 0), WriteOff(K, 6, 70, 10)]


def lines_by(lines, key):  # type: ignore[no-untyped-def]
    out: dict[tuple[str, str], tuple[int, int]] = {}
    for ln in lines:
        a, p = out.get(key(ln), (0, 0))
        out[key(ln)] = (a + ln.allowance_cents, p + ln.pnl_cents)
    return out


def test_movement_lines() -> None:
    lines = allowance_movement(OPENING, CLOSING, WRITE_OFFS, {}, {K: 25})
    by = lines_by(lines, lambda ln: (ln.stage, ln.line))
    assert by[("1", "originations")] == (40, 40)
    assert by[("1", "derecognitions_and_repayments")] == (-30, -30)
    assert by[("1", "transfers_between_stages")] == (-50, 0)
    assert by[("2", "transfers_between_stages")] == (50, 0)
    assert by[("1", "remeasurement")] == (20, 20)
    assert by[("2", "remeasurement")] == (150, 150)
    assert by[("2", "write_offs_utilised")] == (-80, 0)
    assert by[("2", "write_offs_in_excess_of_allowance")] == (0, 920)
    assert by[("none", "write_offs_in_excess_of_allowance")] == (0, 70)
    assert by[("none", "recoveries")] == (0, -10)
    assert by[("overlay", "overlays")] == (25, 25)
    totals = lines_by(lines, lambda ln: ("all", ln.line))
    assert totals[("all", "opening")][0] == 260
    assert totals[("all", "closing")][0] == 385


def test_p_and_l_identity_to_zero_difference() -> None:
    lines = allowance_movement(OPENING, CLOSING, WRITE_OFFS, {}, {K: 25})
    (r,) = reconcile(lines, {K: 260}, {K: 385}, {K: 1_070}, {K: 10})
    assert r.pnl_charge_cents == 1_185
    assert r.identity_difference_cents == 0
    assert r.rollforward_difference_cents == 0
    assert_reconciled([r])


def test_model_change_split_with_a_bridge() -> None:
    """Closing at opening parameters: B = 180 instead of 200. Remeasurement for B becomes
    180 - 50 = 130 and model and scenario changes +20; totals unchanged."""
    bridge = [Position(K, 1, 1, 120), Position(K, 2, 2, 180), Position(K, 5, 1, 40)]
    lines = allowance_movement(OPENING, CLOSING, WRITE_OFFS, {}, {K: 25}, bridge)
    by = lines_by(lines, lambda ln: (ln.stage, ln.line))
    assert by[("2", "remeasurement")] == (130, 130)
    assert by[("2", "model_and_scenario_changes")] == (20, 20)
    (r,) = reconcile(lines, {K: 260}, {K: 385}, {K: 1_070}, {K: 10})
    assert r.reconciled and r.pnl_charge_cents == 1_185


def test_a_break_is_detected_and_raises() -> None:
    """If the stored closing allowance disagrees with the movement (one cent off), block."""
    lines = allowance_movement(OPENING, CLOSING, WRITE_OFFS, {}, {K: 25})
    (r,) = reconcile(lines, {K: 260}, {K: 386}, {K: 1_070}, {K: 10})
    assert r.identity_difference_cents == -1 and r.rollforward_difference_cents == 1
    with pytest.raises(ReconciliationError, match="capital"):
        assert_reconciled([r])


def test_missing_write_off_in_ledger_breaks_identity() -> None:
    lines = allowance_movement(OPENING, CLOSING, WRITE_OFFS, {}, {K: 25})
    (r,) = reconcile(lines, {K: 260}, {K: 385}, {K: 1_000}, {K: 10})
    assert r.identity_difference_cents == 70 and not r.reconciled
