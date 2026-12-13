"""Allowance movement between two runs and the P&L identity check (phase 6).

The closing totals and the write-off ledger are read independently of the movement, so
the identity is a real control: if they disagree, the closing run is blocked.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Sequence
from datetime import date

import pandas as pd

from db.store import Connection
from engine.ecl import ResultRow
from engine.movement import (
    LINES,
    MovementLine,
    Position,
    Reconciliation,
    WriteOff,
    allowance_movement,
    reconcile,
)


def run_meta(con: Connection, run_id: str) -> tuple[date, str, str]:
    row = con.execute(
        "SELECT reporting_date, parameter_version, parameter_hash FROM runs WHERE run_id = ?",
        [run_id],
    ).fetchone()
    if row is None:
        raise LookupError(f"run {run_id} not found")
    return row[0], str(row[1]), str(row[2])


def stored_positions(con: Connection, run_id: str, classes: Sequence[str]) -> list[Position]:
    rows = con.execute(
        "SELECT exposure_class, exposure_id, stage, ecl_cents FROM run_results "
        "WHERE run_id = ? AND scenario = 'weighted' AND list_contains(?, exposure_class)",
        [run_id, list(classes)],
    ).fetchall()
    return [Position(r[0], int(r[1]), None if r[2] is None else int(r[2]), int(r[3])) for r in rows]


def positions_from_rows(rows: Sequence[ResultRow], classes: Sequence[str]) -> list[Position]:
    return [
        Position(r.exposure_class, r.exposure_id, r.stage, r.ecl_cents)
        for r in rows
        if r.scenario == "weighted" and r.exposure_class in classes
    ]


def stored_overlays(con: Connection, run_id: str) -> dict[str, int]:
    return {
        str(cls): int(total)
        for cls, total in con.execute(
            "SELECT exposure_class, sum(amount_cents) FROM run_overlays "
            "WHERE run_id = ? GROUP BY 1",
            [run_id],
        ).fetchall()
    }


def write_offs_between(
    con: Connection, after: date, until: date, classes: Sequence[str]
) -> list[WriteOff]:
    rows = con.execute(
        "SELECT exposure_class, exposure_id, amount_cents, recovery_cents FROM write_offs "
        "WHERE write_off_date > ? AND write_off_date <= ? AND list_contains(?, exposure_class)",
        [after, until, list(classes)],
    ).fetchall()
    return [WriteOff(r[0], None if r[1] is None else int(r[1]), int(r[2]), int(r[3])) for r in rows]


def ledger_totals(
    con: Connection, after: date, until: date, classes: Sequence[str]
) -> tuple[dict[str, int], dict[str, int]]:
    """Write-offs and recoveries per class straight from the ledger (independent sums)."""
    rows = con.execute(
        "SELECT exposure_class, sum(amount_cents), sum(recovery_cents) FROM write_offs "
        "WHERE write_off_date > ? AND write_off_date <= ? AND list_contains(?, exposure_class) "
        "GROUP BY 1",
        [after, until, list(classes)],
    ).fetchall()
    return {r[0]: int(r[1]) for r in rows}, {r[0]: int(r[2]) for r in rows}


def allowance_totals(con: Connection, run_id: str, classes: Sequence[str]) -> dict[str, int]:
    """Model ECL + overlays per class as stored for a run."""
    totals: dict[str, int] = defaultdict(int)
    for cls, ecl in con.execute(
        "SELECT exposure_class, sum(ecl_cents) FROM run_results WHERE run_id = ? "
        "AND scenario = 'weighted' AND list_contains(?, exposure_class) GROUP BY 1",
        [run_id, list(classes)],
    ).fetchall():
        totals[cls] += int(ecl)
    for cls, amount in stored_overlays(con, run_id).items():
        if cls in classes:
            totals[cls] += amount
    return dict(totals)


def build(
    con: Connection,
    opening_run_id: str,
    closing_date: date,
    closing_rows: Sequence[ResultRow],
    closing_overlays: dict[str, int],
    classes: Sequence[str],
    bridge_rows: Sequence[ResultRow] | None = None,
) -> tuple[list[MovementLine], list[Reconciliation]]:
    opening_date, _, _ = run_meta(con, opening_run_id)
    if closing_date <= opening_date:
        raise ValueError("closing date must be after the opening run's date")
    opening_overlays = {
        k: v for k, v in stored_overlays(con, opening_run_id).items() if k in classes
    }
    closing_overlays = {k: v for k, v in closing_overlays.items() if k in classes}
    lines = allowance_movement(
        stored_positions(con, opening_run_id, classes),
        positions_from_rows(closing_rows, classes),
        write_offs_between(con, opening_date, closing_date, classes),
        opening_overlays,
        closing_overlays,
        None if bridge_rows is None else positions_from_rows(bridge_rows, classes),
    )
    closing_totals: dict[str, int] = defaultdict(int)
    for r in closing_rows:
        if r.scenario == "weighted" and r.exposure_class in classes:
            closing_totals[r.exposure_class] += r.ecl_cents
    for cls, amount in closing_overlays.items():
        closing_totals[cls] += amount
    wo, rec = ledger_totals(con, opening_date, closing_date, classes)
    recs = reconcile(lines, allowance_totals(con, opening_run_id, classes), closing_totals, wo, rec)
    return lines, recs


def frames(
    closing_run_id: str,
    opening_run_id: str,
    lines: Sequence[MovementLine],
    recs: Sequence[Reconciliation],
) -> tuple[pd.DataFrame, pd.DataFrame]:
    mv = pd.DataFrame(
        [
            {"closing_run_id": closing_run_id, "opening_run_id": opening_run_id, **ln.__dict__}
            for ln in lines
        ]
    )
    rc = pd.DataFrame(
        [
            {
                "closing_run_id": closing_run_id,
                "opening_run_id": opening_run_id,
                "exposure_class": r.exposure_class,
                "opening_cents": r.opening_cents,
                "closing_cents": r.closing_cents,
                "write_offs_cents": r.write_offs_cents,
                "recoveries_cents": r.recoveries_cents,
                "pnl_charge_cents": r.pnl_charge_cents,
                "difference_cents": r.identity_difference_cents,
                "status": "reconciled" if r.reconciled else "broken",
            }
            for r in recs
        ]
    )
    return mv, rc


def movement_table(con: Connection, closing_run_id: str) -> pd.DataFrame:
    """Roll-forward by line (rows) and class (columns), EUR m, allowance effect; the P&L-only
    lines (excess write-offs, recoveries) are shown in the reconciliation table."""
    df = con.execute(
        "SELECT line, exposure_class, sum(allowance_cents) / 1e8 AS eur_m "
        "FROM allowance_movements WHERE closing_run_id = ? GROUP BY 1, 2",
        [closing_run_id],
    ).df()
    table = df.pivot_table(index="line", columns="exposure_class", values="eur_m", aggfunc="sum")
    order = [ln for ln in LINES if ln in table.index]
    table = table.reindex(order).fillna(0.0)
    table["total"] = table.sum(axis=1)
    return table.reset_index()


def stage_movement_table(con: Connection, closing_run_id: str, exposure_class: str) -> pd.DataFrame:
    """Roll-forward for one class by line (rows) and stage (columns), EUR m."""
    df = con.execute(
        "SELECT line, stage, sum(allowance_cents) / 1e8 AS eur_m FROM allowance_movements "
        "WHERE closing_run_id = ? AND exposure_class = ? GROUP BY 1, 2",
        [closing_run_id, exposure_class],
    ).df()
    table = df.pivot_table(index="line", columns="stage", values="eur_m", aggfunc="sum")
    table = table.reindex([ln for ln in LINES if ln in table.index]).fillna(0.0)
    table["total"] = table.sum(axis=1)
    return table.reset_index()


def reconciliation_table(con: Connection, closing_run_id: str) -> pd.DataFrame:
    return con.execute(
        "SELECT exposure_class, opening_cents / 1e8 AS opening_m, closing_cents / 1e8 AS "
        "closing_m, write_offs_cents / 1e8 AS write_offs_m, recoveries_cents / 1e8 AS "
        "recoveries_m, pnl_charge_cents / 1e8 AS pnl_charge_m, difference_cents, status "
        "FROM reconciliations WHERE closing_run_id = ? ORDER BY 1",
        [closing_run_id],
    ).df()
