"""Run and store stress tests against a base run (stress lab, phase 8)."""

from __future__ import annotations

import json
import uuid
from collections import defaultdict
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

import pandas as pd

from db.audit import audit
from db.runner import compute, load_macro, load_params
from db.store import Connection, insert_df
from db.views import _MERCHANT_OF, resolve_run
from engine.merchant_liability import EXPOSURE_CLASS as LIABILITY
from engine.stress import ScenarioExposure, StressLine, defaulted_ecl, shock_sector

KINDS = ("single_name", "sector_shock", "correlated_downturn")


def _base_by_class(con: Connection, run_id: str) -> dict[str, int]:
    return {
        str(c): int(v)
        for c, v in con.execute(
            "SELECT exposure_class, sum(ecl_cents) FROM run_results WHERE run_id = ? "
            "AND scenario = 'weighted' GROUP BY 1",
            [run_id],
        ).fetchall()
    }


def _single_name(
    con: Connection, run_id: str, merchant_ids: list[int], weights: dict[str, Decimal]
) -> dict[str, int]:
    stressed = _base_by_class(con, run_id)
    for cls, merchant_sql in _MERCHANT_OF.items():
        rows = con.execute(
            f"SELECT r.exposure_id, r.scenario, r.pd, r.lgd, r.ead_cents, r.ecl_cents "
            f"FROM run_results r WHERE r.run_id = ? AND r.exposure_class = ? "
            f"AND list_contains(?, {merchant_sql})",
            [run_id, cls, merchant_ids],
        ).fetchall()
        by_exp: dict[int, dict[str, Any]] = defaultdict(lambda: {"lgd": {}, "ead": 0, "ecl": 0})
        for exp_id, scen, pd_, lgd, ead, ecl in rows:
            e = by_exp[int(exp_id)]
            if scen == "weighted":
                e["ecl"], e["ead"] = int(ecl), int(ead)
            elif cls == LIABILITY:
                # liability ECL_s = PD_s x LGD_s x NEAD_s: recover LGD_s x NEAD_s per scenario
                e["lgd"][scen] = (
                    Decimal(int(ecl)) / Decimal(str(pd_)) / max(1, int(ead))
                    if pd_ and pd_ > 0
                    else Decimal(str(lgd))
                )
            else:
                e["lgd"][scen] = Decimal(str(lgd))
        for exp_id, e in by_exp.items():
            if not e["lgd"]:
                continue
            x = ScenarioExposure(cls, exp_id, e["lgd"], e["ead"], e["ecl"])
            stressed[cls] = stressed.get(cls, 0) - x.ecl_cents + defaulted_ecl(x, weights)
    return stressed


def _from_rows(rows: list[Any], scenario: str) -> dict[str, int]:
    """Class totals from one stored row type ('weighted', or a single scenario), so unchanged
    exposures reproduce the base to the cent."""
    out: dict[str, int] = defaultdict(int)
    for r in rows:
        if r.scenario == scenario:
            out[r.exposure_class] += r.ecl_cents
    return dict(out)


def run_stress(
    con: Connection,
    kind: str,
    spec: dict[str, Any],
    run_id: str | None = None,
    created_by: str = "stress_lab",
) -> str:
    if kind not in KINDS:
        raise ValueError(f"unknown stress kind {kind}")
    run = resolve_run(con, run_id)
    rid = run["run_id"]
    params = load_params(con, run["parameter_version"])
    weights = params.scenario_weights()
    base = _base_by_class(con, rid)
    reporting = datetime.fromisoformat(run["reporting_date"]).date()
    if kind == "single_name":
        ids = [int(x) for x in spec.get("merchant_ids", [])]
        if not ids:
            raise ValueError("name at least one merchant to fail")
        stressed = _single_name(con, rid, ids, weights)
    else:
        macro = load_macro(con)
        for shock in spec.get("sector_shocks", []):
            macro = shock_sector(macro, str(shock["index"]), Decimal(str(shock["points"])))
        # correlated downturn: all weight on the severe scenario
        row_type = "severe" if kind == "correlated_downturn" else "weighted"
        if kind == "sector_shock" and not spec.get("sector_shocks"):
            raise ValueError("a sector shock needs at least one index and size")
        rows = compute(con, params, reporting, with_liability=True, macro=macro).results
        stressed = _from_rows(rows, row_type)
    stress_id = f"stress-{datetime.now(UTC):%Y%m%dT%H%M%S}-{uuid.uuid4().hex[:6]}"
    own_funds = int(Decimal(str(params.get("own_funds_eur"))) * 100)
    con.execute("BEGIN TRANSACTION")
    try:
        insert_df(
            con,
            "stress_runs",
            pd.DataFrame(
                [
                    {
                        "stress_id": stress_id,
                        "base_run_id": rid,
                        "kind": kind,
                        "spec": json.dumps(spec, sort_keys=True),
                        "own_funds_cents": own_funds,
                        "created_by": created_by,
                        "created_at": datetime.now(UTC),
                    }
                ]
            ),
        )
        audit(
            con,
            created_by,
            "stress.run",
            "stress",
            stress_id,
            None,
            {"kind": kind, "base_run_id": rid, "spec": spec},
        )
        insert_df(
            con,
            "stress_results",
            pd.DataFrame(
                [
                    {
                        "stress_id": stress_id,
                        "exposure_class": c,
                        "base_cents": base.get(c, 0),
                        "stressed_cents": stressed.get(c, 0),
                    }
                    for c in sorted(set(base) | set(stressed))
                ]
            ),
        )
        con.execute("COMMIT")
    except Exception:
        con.execute("ROLLBACK")
        raise
    return stress_id


def stress_result(con: Connection, stress_id: str) -> dict[str, Any]:
    head = con.execute(
        "SELECT stress_id, base_run_id, kind, CAST(spec AS VARCHAR), own_funds_cents, created_by, "
        "CAST(created_at AS VARCHAR) FROM stress_runs WHERE stress_id = ?",
        [stress_id],
    ).fetchone()
    if head is None:
        raise LookupError(f"stress {stress_id} not found")
    lines = [
        StressLine(str(c), int(b), int(s))
        for c, b, s in con.execute(
            "SELECT exposure_class, base_cents, stressed_cents FROM stress_results "
            "WHERE stress_id = ? ORDER BY 1",
            [stress_id],
        ).fetchall()
    ]
    ifrs9 = [ln for ln in lines if ln.exposure_class != LIABILITY]
    own = int(head[4])
    extra_ifrs9 = sum(ln.increase_cents for ln in ifrs9)
    extra_all = sum(ln.increase_cents for ln in lines)
    return {
        "stress_id": head[0],
        "base_run_id": head[1],
        "kind": head[2],
        "spec": json.loads(head[3]),
        "created_by": head[5],
        "created_at": head[6],
        "own_funds_eur": own / 100,
        "lines": [
            {
                "exposure_class": ln.exposure_class,
                "base_eur": ln.base_cents / 100,
                "stressed_eur": ln.stressed_cents / 100,
                "increase_eur": ln.increase_cents / 100,
            }
            for ln in lines
        ],
        "increase_ifrs9_eur": extra_ifrs9 / 100,
        "increase_total_eur": extra_all / 100,
        "increase_ifrs9_share_of_own_funds": extra_ifrs9 / own,
        "increase_total_share_of_own_funds": extra_all / own,
    }
