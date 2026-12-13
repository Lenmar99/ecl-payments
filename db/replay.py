"""H1 2026 replay (`make replay`): value the trade receivables book at every month-end from
the opening date and split it into the one-off names (single counterparty event, legacy
clean-up) and the baseline book, so the model's timing can be compared with recognition at
write-off (the reported basis)."""

from __future__ import annotations

import argparse
import json
import uuid
from collections import defaultdict
from datetime import UTC, date, datetime, timedelta
from typing import Any

import pandas as pd

from datagen.config import load_config
from db.audit import audit
from db.runner import latest_snapshot, load_macro, load_params, load_trade_receivables
from db.store import DEFAULT_DB, Connection, connect, insert_df
from engine.receivables import trade_receivables_ecl
from engine.scenarios import PdShifter

ONE_OFFS = ("single_counterparty_event", "legacy_clean_up")


def month_ends(start: date, end: date) -> list[date]:
    out, d = [start], start
    while d < end:
        nxt = date(d.year + (d.month == 12), d.month % 12 + 1, 1)
        d = min(end, date(nxt.year + (nxt.month == 12), nxt.month % 12 + 1, 1) - timedelta(days=1))
        out.append(d)
    return out


def groups(con: Connection, after: date, until: date) -> dict[int, str]:
    """Counterparties behind the one-off events written off in the period."""
    return {
        int(cp): str(reason)
        for cp, reason in con.execute(
            "SELECT DISTINCT counterparty_id, reason FROM write_offs WHERE exposure_class = "
            "'trade_receivables' AND list_contains(?, reason) AND write_off_date > ? AND "
            "write_off_date <= ?",
            [list(ONE_OFFS), after, until],
        ).fetchall()
    }


def build_replay(
    con: Connection, version: str = "v1", start: date | None = None, created_by: str = "system"
) -> str:
    cfg = load_config().targets["targets"]
    snapshot_id, end = latest_snapshot(con)
    start = start or cfg["opening_balance_sheet"]["date"]
    params = load_params(con, version)
    shifter = PdShifter(params, load_macro(con))
    grp = groups(con, start, end)
    points = []
    for d in month_ends(start, end):
        acc: dict[str, list[int]] = defaultdict(lambda: [0, 0])
        for r in trade_receivables_ecl(load_trade_receivables(con, d, params), params, shifter):
            g = grp.get(r.receivable.counterparty_id, "baseline")
            acc[g][0] += r.receivable.amount_cents
            acc[g][1] += r.result.ecl_cents
        wo: dict[str, int] = defaultdict(int)
        for cp, amount in con.execute(
            "SELECT counterparty_id, sum(amount_cents) FROM write_offs WHERE exposure_class = "
            "'trade_receivables' AND write_off_date > ? AND write_off_date <= ? GROUP BY 1",
            [start, d],
        ).fetchall():
            wo[grp.get(int(cp), "baseline")] += int(amount)
        for g in ("baseline", *ONE_OFFS):
            points.append(
                {
                    "as_of": d,
                    "grp": g,
                    "exposure_cents": acc[g][0],
                    "allowance_cents": acc[g][1],
                    "write_offs_to_date_cents": wo[g],
                }
            )
    replay_id = f"replay-{datetime.now(UTC):%Y%m%dT%H%M%S}-{uuid.uuid4().hex[:6]}"
    reported = {
        "write_offs_h1_2025_eur": cfg["write_offs_eur"]["h1_2025"],
        "write_offs_h1_2026_eur": cfg["write_offs_eur"]["h1_2026"],
        "pnl_charge_h1_2025_eur": cfg["pnl_charge_eur"]["h1_2025"],
        "pnl_charge_h1_2026_eur": cfg["pnl_charge_eur"]["h1_2026"],
    }
    insert_df(
        con,
        "replays",
        pd.DataFrame(
            [
                {
                    "replay_id": replay_id,
                    "parameter_version": version,
                    "parameter_hash": params.hash(),
                    "snapshot_id": snapshot_id,
                    "from_date": start,
                    "to_date": end,
                    "reported": json.dumps(reported),
                    "created_at": datetime.now(UTC),
                }
            ]
        ),
    )
    insert_df(con, "replay_points", pd.DataFrame([{"replay_id": replay_id, **p} for p in points]))
    audit(
        con,
        created_by,
        "replay.create",
        "replay",
        replay_id,
        None,
        {"parameter_hash": params.hash(), "snapshot_id": snapshot_id},
    )
    return replay_id


def _iso(d: Any) -> str:
    return str(d.date() if hasattr(d, "date") else d)


def replay_summary(con: Connection, replay_id: str | None = None) -> dict[str, Any]:
    head = con.execute(
        "SELECT replay_id, parameter_version, parameter_hash, snapshot_id, from_date, to_date, "
        "CAST(reported AS VARCHAR) FROM replays "
        + ("WHERE replay_id = ? " if replay_id else "")
        + "ORDER BY created_at DESC LIMIT 1",
        [replay_id] if replay_id else [],
    ).fetchone()
    if head is None:
        raise LookupError("no replay: run `make replay`")
    rid, version, phash, snapshot, start, end, reported_json = head
    reported = json.loads(reported_json)
    pts = con.execute(
        "SELECT as_of, grp, exposure_cents, allowance_cents, write_offs_to_date_cents "
        "FROM replay_points WHERE replay_id = ? ORDER BY as_of, grp",
        [rid],
    ).df()
    first, last = pts["as_of"].min(), pts["as_of"].max()

    def at(g: str, d: Any, col: str) -> float:
        v = pts[(pts["grp"] == g) & (pts["as_of"] == d)][col]
        return float(v.iloc[0]) / 100 if len(v) else 0.0

    by_group = {}
    for g in ("baseline", *ONE_OFFS):
        opening, closing = at(g, first, "allowance_cents"), at(g, last, "allowance_cents")
        written = at(g, last, "write_offs_to_date_cents")
        by_group[g] = {
            "opening_allowance_eur": opening,
            "closing_allowance_eur": closing,
            "write_offs_eur": written,
            "model_charge_eur": written + closing - opening,
        }
    event_wo = {
        str(r): float(a) / 100
        for r, a in con.execute(
            "SELECT reason, sum(amount_cents) FROM write_offs WHERE exposure_class = "
            "'trade_receivables' AND list_contains(?, reason) AND write_off_date > ? AND "
            "write_off_date <= ? GROUP BY 1",
            [list(ONE_OFFS), start, end],
        ).fetchall()
    }
    baseline = by_group["baseline"]["model_charge_eur"]
    one_off_write_offs = sum(event_wo.values())
    reported_total = reported["pnl_charge_h1_2026_eur"]
    reported_baseline = reported["pnl_charge_h1_2025_eur"]
    records: list[dict[Any, Any]] = pts.to_dict("records")
    single_loss = event_wo.get("single_counterparty_event", 0.0)
    wo_date = con.execute(
        "SELECT min(write_off_date) FROM write_offs WHERE reason = 'single_counterparty_event' "
        "AND write_off_date > ?",
        [start],
    ).fetchone()
    first_provisioned = next(
        (
            _iso(r["as_of"])
            for r in records
            if r["grp"] == "single_counterparty_event"
            and int(r["allowance_cents"]) / 100 >= 0.5 * single_loss
        ),
        None,
    )
    legacy = by_group["legacy_clean_up"]
    model_one_off_charge = sum(by_group[g]["model_charge_eur"] for g in ONE_OFFS)
    return {
        "replay_id": rid,
        "parameter_version": version,
        "parameter_hash": phash,
        "fx_eur_usd": float(load_params(con, str(version)).get("fx_eur_usd")),
        "snapshot_id": snapshot,
        "from_date": str(start),
        "to_date": str(end),
        "reported": reported,
        "by_group": by_group,
        "one_off_write_offs_eur": event_wo,
        "baseline": {
            "model_charge_eur": baseline,
            "reported_eur": reported_baseline,
            "variance": baseline / reported_baseline - 1,
        },
        "stress": {
            "one_off_write_offs_eur": one_off_write_offs,
            "reported_eur": reported_total - reported_baseline,
            "variance": one_off_write_offs / (reported_total - reported_baseline) - 1,
        },
        "reported_basis_total": {
            "replay_eur": baseline + one_off_write_offs,
            "reported_eur": reported_total,
            "variance": (baseline + one_off_write_offs) / reported_total - 1,
        },
        "model_basis": {
            "h1_charge_eur": baseline + model_one_off_charge,
            "one_off_charge_in_period_eur": model_one_off_charge,
            "provisioned_before_period_eur": legacy["opening_allowance_eur"]
            + by_group["single_counterparty_event"]["opening_allowance_eur"],
            "legacy_share_provisioned_at_opening": legacy["opening_allowance_eur"]
            / max(event_wo.get("legacy_clean_up", 0.0), 1e-9),
            "single_counterparty_write_off_date": str(wo_date[0])
            if wo_date and wo_date[0]
            else None,
            "single_counterparty_first_month_end_half_provisioned": first_provisioned,
        },
        "timeline": [
            {
                "as_of": _iso(r["as_of"]),
                "grp": r["grp"],
                "exposure_eur": int(r["exposure_cents"]) / 100,
                "allowance_eur": int(r["allowance_cents"]) / 100,
                "write_offs_to_date_eur": int(r["write_offs_to_date_cents"]) / 100,
            }
            for r in records
        ],
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--db", default=str(DEFAULT_DB))
    ap.add_argument("--version", default="v1")
    args = ap.parse_args(argv)
    con = connect(args.db)
    rid = build_replay(con, args.version)
    s = replay_summary(con, rid)
    m = 1e6
    print(
        f"Replay {rid} ({s['from_date']} to {s['to_date']}, parameters {s['parameter_version']})\n"
    )
    print("Trade receivables, EUR m      opening  closing  write-offs  model charge")
    for g, v in s["by_group"].items():
        print(
            f"  {g:28s}{v['opening_allowance_eur'] / m:8.3f} {v['closing_allowance_eur'] / m:8.3f}"
            f" {v['write_offs_eur'] / m:10.3f} {v['model_charge_eur'] / m:12.3f}"
        )
    b, st, t = s["baseline"], s["stress"], s["reported_basis_total"]
    print(
        f"\nBaseline charge (model)          {b['model_charge_eur'] / m:7.3f}  vs reported H1 2025 "
        f"{b['reported_eur'] / m:.3f}  ({b['variance']:+.1%})"
    )
    print(
        f"One-off events (written off)     {st['one_off_write_offs_eur'] / m:7.3f}  vs reported "
        f"increase {st['reported_eur'] / m:.3f}  ({st['variance']:+.1%})"
    )
    print(
        f"Replay on reported basis         {t['replay_eur'] / m:7.3f}  vs reported H1 2026 "
        f"{t['reported_eur'] / m:.3f}  ({t['variance']:+.1%})"
    )
    mb = s["model_basis"]
    print(
        f"\nModel basis: H1 2026 charge {mb['h1_charge_eur'] / m:.3f}; "
        "provisioned before 1 Jan 2026 "
        f"{mb['provisioned_before_period_eur'] / m:.3f} "
        f"(legacy clean-up {mb['legacy_share_provisioned_at_opening']:.0%} covered at opening)"
    )
    print(
        "Single counterparty: half provisioned by "
        f"{mb['single_counterparty_first_month_end_half_provisioned']}"
        f", written off {mb['single_counterparty_write_off_date']}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
