"""Reproduce a run from its ID (`make reproduce RUN=...`): the phase 9 acceptance test.

A run is reproducible when its data snapshot and parameter set are unchanged: the engine is
re-run on the same date with the overlays the run applied, and every stored result row must
come back identical (to the cent and to the last bit of each PD and LGD), on both the IFRS 9
basis (run_results) and the US GAAP basis (run_results_us_gaap).
"""

from __future__ import annotations

import argparse
from dataclasses import dataclass, field
from typing import Any

from db.audit import audit
from db.runner import compute, load_params
from db.seed import DATA_TABLES
from db.store import DEFAULT_DB, Connection, connect, content_hash
from engine.overlays import AppliedOverlay

KEY = ("exposure_class", "exposure_id", "scenario")


@dataclass
class Reproduction:
    run_id: str
    reproducible: bool
    identical: bool
    checks: list[dict[str, Any]] = field(default_factory=list)
    rows_compared: int = 0
    differences: list[dict[str, Any]] = field(default_factory=list)


def reproduce_run(con: Connection, run_id: str, user: str = "system") -> Reproduction:
    row = con.execute(
        "SELECT reporting_date, parameter_version, parameter_hash, snapshot_id FROM runs "
        "WHERE run_id = ?",
        [run_id],
    ).fetchone()
    if row is None:
        raise LookupError(f"run {run_id} not found")
    reporting_date, version, phash, snapshot = row
    params = load_params(con, str(version))
    current_snapshot = content_hash(con, DATA_TABLES)
    checks = [
        {
            "check": "parameter set unchanged",
            "expected": phash,
            "actual": params.hash(),
            "passed": params.hash() == phash,
        },
        {
            "check": "data snapshot unchanged",
            "expected": snapshot,
            "actual": current_snapshot,
            "passed": current_snapshot == snapshot,
        },
    ]
    rep = Reproduction(run_id, all(c["passed"] for c in checks), False, checks)
    if not rep.reproducible:
        audit(
            con,
            user,
            "run.reproduce",
            "run",
            run_id,
            None,
            {"reproducible": False, "checks": checks},
        )
        return rep
    overlays = [
        AppliedOverlay(int(r[0]), str(r[1]), r[2], int(r[3]))
        for r in con.execute(
            "SELECT overlay_id, exposure_class, segment, amount_cents FROM run_overlays "
            "WHERE run_id = ? ORDER BY overlay_id",
            [run_id],
        ).fetchall()
    ]
    liab = con.execute(
        "SELECT count(*) FROM run_results WHERE run_id = ? AND exposure_class = "
        "'merchant_liability_economic'",
        [run_id],
    ).fetchone()
    has_liability = bool(liab and liab[0])
    out = compute(con, params, reporting_date, with_liability=has_liability, overlays=overlays)
    stored = {
        (table, *r[:3]): tuple(r[3:])
        for table in ("run_results", "run_results_us_gaap")
        for r in con.execute(
            "SELECT exposure_class, exposure_id, scenario, stage, pd, lgd, ead_cents, ecl_cents "
            f"FROM {table} WHERE run_id = ?",
            [run_id],
        ).fetchall()
    }
    fresh = {
        (table, r.exposure_class, r.exposure_id, r.scenario): (
            r.stage,
            r.pd,
            r.lgd,
            r.ead_cents,
            r.ecl_cents,
        )
        for table, rows in (("run_results", out.results), ("run_results_us_gaap", out.us_gaap))
        for r in rows
    }
    diffs = []
    for key in sorted(set(stored) | set(fresh), key=str):
        if stored.get(key) != fresh.get(key):
            diffs.append({"key": key, "stored": stored.get(key), "reproduced": fresh.get(key)})
    rep.rows_compared = len(stored)
    rep.differences = diffs[:20]
    rep.identical = not diffs
    audit(
        con,
        user,
        "run.reproduce",
        "run",
        run_id,
        None,
        {
            "reproducible": True,
            "identical": rep.identical,
            "rows_compared": len(stored),
            "differences": len(diffs),
        },
    )
    return rep


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("run_id", nargs="?")
    ap.add_argument("--db", default=str(DEFAULT_DB))
    args = ap.parse_args(argv)
    con = connect(args.db)
    run_ids = (
        [args.run_id]
        if args.run_id
        else [
            r[0]
            for r in con.execute(
                "SELECT run_id FROM runs WHERE status = 'succeeded' ORDER BY created_at"
            ).fetchall()
        ]
    )
    failures = 0
    for rid in run_ids:
        rep = reproduce_run(con, rid)
        status = (
            "identical"
            if rep.identical
            else f"{len(rep.differences)}+ differences"
            if rep.reproducible
            else "not reproducible: " + ", ".join(c["check"] for c in rep.checks if not c["passed"])
        )
        print(f"{rid}: {status} ({rep.rows_compared} rows)")
        failures += not rep.identical
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
