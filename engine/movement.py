"""Allowance movement (IFRS 7 roll-forward) and the P&L identity (docs/ecl-concept.md).

Per exposure, comparing the opening and closing runs:

- closing only                -> originations (at closing stage)
- opening only, written off   -> write-offs: allowance utilised; the write-off amount in excess
                                 of the allowance goes straight to P&L
- opening only, not written off -> derecognitions and repayments
- in both                     -> transfers between stages (opening allowance moves stage),
                                 then remeasurement (closing at opening parameters - opening)
- parameter change            -> model and scenario changes (closing - closing at opening
                                 parameters); zero when both runs share a parameter set
- overlays                    -> closing overlays - opening overlays (reported separately)
- write-offs of exposures that were not in the opening position go straight to P&L
- recoveries reduce the charge

Roll-forward:  closing = opening + originations + derecognitions + transfers + remeasurement
                         + model changes + overlays - write-offs utilised + FX
P&L identity:  charge  = write-offs + closing - opening - recoveries   (difference must be 0)
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass

LINES = (
    "opening",
    "originations",
    "derecognitions_and_repayments",
    "transfers_between_stages",
    "remeasurement",
    "model_and_scenario_changes",
    "overlays",
    "write_offs_utilised",
    "write_offs_in_excess_of_allowance",
    "recoveries",
    "fx",
    "closing",
)
MOVEMENT_LINES = LINES[1:-1]
OVERLAY_STAGE = "overlay"


class ReconciliationError(RuntimeError):
    """The P&L identity or the roll-forward does not hold; the run must be blocked."""


@dataclass(frozen=True)
class Position:
    exposure_class: str
    exposure_id: int
    stage: int | None
    ecl_cents: int


@dataclass(frozen=True)
class WriteOff:
    exposure_class: str
    exposure_id: int | None
    amount_cents: int
    recovery_cents: int


@dataclass(frozen=True)
class MovementLine:
    exposure_class: str
    stage: str  # '1', '2', '3', 'none' or 'overlay'
    line: str
    allowance_cents: int  # effect on the allowance balance
    pnl_cents: int  # effect on the P&L credit-loss charge


@dataclass(frozen=True)
class Reconciliation:
    exposure_class: str
    opening_cents: int
    closing_cents: int
    write_offs_cents: int
    recoveries_cents: int
    pnl_charge_cents: int
    rollforward_difference_cents: int

    @property
    def identity_difference_cents(self) -> int:
        expected = (
            self.write_offs_cents + self.closing_cents - self.opening_cents - self.recoveries_cents
        )
        return self.pnl_charge_cents - expected

    @property
    def reconciled(self) -> bool:
        return self.identity_difference_cents == 0 and self.rollforward_difference_cents == 0


def _stage(s: int | None) -> str:
    return "none" if s is None else str(s)


def allowance_movement(
    opening: Sequence[Position],
    closing: Sequence[Position],
    write_offs: Sequence[WriteOff],
    opening_overlays: Mapping[str, int],
    closing_overlays: Mapping[str, int],
    bridge: Sequence[Position] | None = None,
) -> list[MovementLine]:
    """Movement lines aggregated by class, stage and line.

    `bridge` is the closing position valued with the opening parameters (needed only when
    the parameter set changed); without it, model and scenario changes are zero.
    """
    o = {(p.exposure_class, p.exposure_id): p for p in opening}
    c = {(p.exposure_class, p.exposure_id): p for p in closing}
    b = {(p.exposure_class, p.exposure_id): p for p in bridge} if bridge is not None else c
    if set(b) != set(c):
        raise ReconciliationError("bridge position must cover exactly the closing exposures")
    wo_by_key: dict[tuple[str, int], int] = defaultdict(int)
    direct: dict[str, int] = defaultdict(int)
    recoveries: dict[str, int] = defaultdict(int)
    for w in write_offs:
        recoveries[w.exposure_class] += w.recovery_cents
        key = (w.exposure_class, w.exposure_id) if w.exposure_id is not None else None
        if key is not None and key in o and key not in c:
            wo_by_key[key] += w.amount_cents
        else:  # not in the opening position (or still open): straight to P&L
            direct[w.exposure_class] += w.amount_cents

    acc: dict[tuple[str, str, str], list[int]] = defaultdict(lambda: [0, 0])

    def add(cls: str, stage: str, line: str, allowance: int, pnl: int) -> None:
        a = acc[(cls, stage, line)]
        a[0] += allowance
        a[1] += pnl

    for key in sorted(set(o) | set(c)):
        cls = key[0]
        if key in o:
            add(cls, _stage(o[key].stage), "opening", o[key].ecl_cents, 0)
        if key in c:
            add(cls, _stage(c[key].stage), "closing", c[key].ecl_cents, 0)
        if key in o and key not in c:
            p = o[key]
            if key in wo_by_key:
                add(cls, _stage(p.stage), "write_offs_utilised", -p.ecl_cents, 0)
                add(
                    cls,
                    _stage(p.stage),
                    "write_offs_in_excess_of_allowance",
                    0,
                    wo_by_key[key] - p.ecl_cents,
                )
            else:
                add(
                    cls,
                    _stage(p.stage),
                    "derecognitions_and_repayments",
                    -p.ecl_cents,
                    -p.ecl_cents,
                )
            continue
        cp, bp = c[key], b[key]
        st = _stage(cp.stage)
        if key not in o:
            add(cls, st, "originations", bp.ecl_cents, bp.ecl_cents)
        else:
            op = o[key]
            if op.stage != cp.stage:
                add(cls, _stage(op.stage), "transfers_between_stages", -op.ecl_cents, 0)
                add(cls, st, "transfers_between_stages", op.ecl_cents, 0)
            delta = bp.ecl_cents - op.ecl_cents
            add(cls, st, "remeasurement", delta, delta)
        change = cp.ecl_cents - bp.ecl_cents
        if change:
            add(cls, st, "model_and_scenario_changes", change, change)

    classes = {k[0] for k in o} | {k[0] for k in c} | set(direct) | set(recoveries)
    classes |= set(opening_overlays) | set(closing_overlays)
    for cls in sorted(classes):
        ov_o, ov_c = opening_overlays.get(cls, 0), closing_overlays.get(cls, 0)
        if ov_o or ov_c:
            add(cls, OVERLAY_STAGE, "opening", ov_o, 0)
            add(cls, OVERLAY_STAGE, "overlays", ov_c - ov_o, ov_c - ov_o)
            add(cls, OVERLAY_STAGE, "closing", ov_c, 0)
        if direct.get(cls):
            add(cls, "none", "write_offs_in_excess_of_allowance", 0, direct[cls])
        if recoveries.get(cls):
            add(cls, "none", "recoveries", 0, -recoveries[cls])
        add(cls, "none", "fx", 0, 0)  # single currency (EUR) in the prototype
    return [
        MovementLine(cls, stage, line, v[0], v[1])
        for (cls, stage, line), v in sorted(
            acc.items(), key=lambda kv: (kv[0][0], kv[0][1], LINES.index(kv[0][2]))
        )
    ]


def reconcile(
    lines: Sequence[MovementLine],
    opening_totals: Mapping[str, int],
    closing_totals: Mapping[str, int],
    write_off_totals: Mapping[str, int],
    recovery_totals: Mapping[str, int],
) -> list[Reconciliation]:
    """Check each class against independently computed totals (from the stored runs and the
    write-off ledger), not against the movement's own opening and closing lines."""
    charge: dict[str, int] = defaultdict(int)
    moved: dict[str, int] = defaultdict(int)
    for ln in lines:
        charge[ln.exposure_class] += ln.pnl_cents
        if ln.line in MOVEMENT_LINES:
            moved[ln.exposure_class] += ln.allowance_cents
    classes = sorted(
        set(opening_totals) | set(closing_totals) | set(write_off_totals) | set(charge)
    )
    out = []
    for cls in classes:
        op, cl = opening_totals.get(cls, 0), closing_totals.get(cls, 0)
        out.append(
            Reconciliation(
                exposure_class=cls,
                opening_cents=op,
                closing_cents=cl,
                write_offs_cents=write_off_totals.get(cls, 0),
                recoveries_cents=recovery_totals.get(cls, 0),
                pnl_charge_cents=charge.get(cls, 0),
                rollforward_difference_cents=cl - (op + moved.get(cls, 0)),
            )
        )
    return out


def assert_reconciled(recs: Sequence[Reconciliation]) -> None:
    broken = [r for r in recs if not r.reconciled]
    if broken:
        detail = "; ".join(
            f"{r.exposure_class}: identity {r.identity_difference_cents} cents, "
            f"roll-forward {r.rollforward_difference_cents} cents"
            for r in broken
        )
        raise ReconciliationError(f"P&L reconciliation failed: {detail}")
