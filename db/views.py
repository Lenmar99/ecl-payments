"""Read models for the front end (phase 7). Every payload carries the run_id it came from,
so each number on screen can link back to its run."""

from __future__ import annotations

import json
from datetime import date
from typing import Any

import pandas as pd

from db.monitoring import monitoring_report
from db.reconciliation import movement_table, reconciliation_table, stage_movement_table
from db.runner import (
    IFRS9_CLASSES,
    latest_snapshot,
    load_params,
    merchants_as_of,
    run_summary,
    scenario_summary,
)
from db.store import Connection
from engine.merchant_liability import EXPOSURE_CLASS as LIABILITY
from engine.receivables import aging_bucket

Json = dict[str, Any]


def records(df: pd.DataFrame) -> list[Json]:
    out: list[Json] = json.loads(df.to_json(orient="records", date_format="iso"))
    return out


def list_runs(con: Connection, limit: int = 50) -> list[Json]:
    return records(
        con.execute(
            "SELECT run_id, CAST(reporting_date AS VARCHAR) AS reporting_date, parameter_version, "
            "parameter_hash, snapshot_id, status, opening_run_id, created_by, "
            "CAST(created_at AS VARCHAR) AS created_at, message FROM runs "
            "ORDER BY created_at DESC LIMIT ?",
            [limit],
        ).df()
    )


def resolve_run(con: Connection, run_id: str | None) -> Json:
    """The requested run, or the latest succeeded run at the snapshot date (preferring one
    with an opening run, so the P&L charge and movement are available)."""
    if run_id is None:
        _, snapshot_date = latest_snapshot(con)
        row = con.execute(
            "SELECT run_id FROM runs WHERE status = 'succeeded' AND reporting_date = ? "
            "ORDER BY opening_run_id IS NOT NULL DESC, created_at DESC LIMIT 1",
            [snapshot_date],
        ).fetchone()
        if row is None:
            raise LookupError("no succeeded run at the snapshot date: run `make close`")
        run_id = str(row[0])
    rows = records(
        con.execute(
            "SELECT run_id, CAST(reporting_date AS VARCHAR) AS reporting_date, parameter_version, "
            "parameter_hash, snapshot_id, status, opening_run_id, created_by, "
            "CAST(created_at AS VARCHAR) AS created_at FROM runs WHERE run_id = ?",
            [run_id],
        ).df()
    )
    if not rows:
        raise LookupError(f"run {run_id} not found")
    run = rows[0]
    run["fx_eur_usd"] = float(load_params(con, run["parameter_version"]).get("fx_eur_usd"))
    if run["opening_run_id"]:
        o = con.execute(
            "SELECT CAST(reporting_date AS VARCHAR) FROM runs WHERE run_id = ?",
            [run["opening_run_id"]],
        ).fetchone()
        run["opening_date"] = o[0] if o else None
    return run


def _one(con: Connection, sql: str, params: list[Any]) -> float | None:
    row = con.execute(sql, params).fetchone()
    return None if row is None or row[0] is None else float(row[0])


BASES = ("ifrs9", "us_gaap")


def check_basis(basis: str) -> bool:
    """True for US GAAP; raises ValueError for an unknown basis."""
    if basis not in BASES:
        raise ValueError(f"unknown accounting basis '{basis}'; choose from {', '.join(BASES)}")
    return basis == "us_gaap"


def portfolio_summary(con: Connection, run_id: str | None, basis: str = "ifrs9") -> Json:
    """Home-screen figures on one accounting basis: IFRS 9 (default) or US GAAP (CECL).
    Merchant liability is economic on both; its accounting figure is the IAS 37 provision
    or the ASC 450 accrual."""
    gaap = check_basis(basis)
    run = resolve_run(con, run_id)
    rid = run["run_id"]
    by_class = run_summary(con, rid, us_gaap=gaap)
    if gaap and not (by_class["basis"] == "US GAAP").any():
        raise LookupError(f"run {rid} has no US GAAP results")
    allowance = by_class[by_class["exposure_class"].isin(IFRS9_CLASSES)]
    total_allowance = float(allowance["total_eur"].sum())
    charge = written = volume = None
    if run["opening_run_id"]:
        if gaap:
            both = us_gaap_charge(con, run)
            charge = both["us_gaap_eur"] if both else None
        else:
            charge = _one(
                con,
                "SELECT sum(pnl_charge_cents) / 100 FROM reconciliations WHERE closing_run_id = ?",
                [rid],
            )
        written = _one(
            con,
            "SELECT sum(write_offs_cents) / 100 FROM reconciliations WHERE closing_run_id = ?",
            [rid],
        )
        volume = _one(
            con,
            "SELECT sum(volume_cents) / 100 FROM merchant_daily WHERE "
            "business_date > ?::DATE AND business_date <= ?::DATE",
            [run["opening_date"], run["reporting_date"]],
        )
    cap = con.execute(
        "SELECT sum(ead_cents) FILTER (WHERE stage = 2), sum(ead_cents) FROM run_results "
        "WHERE run_id = ? AND exposure_class = 'capital' AND scenario = 'weighted'",
        [rid],
    ).fetchone()
    liab = con.execute(
        "WITH r AS (SELECT nead_cents, row_number() OVER (ORDER BY nead_cents DESC) AS rk, "
        f"deposit_shortfall_cents, {'asc450_accrual_cents' if gaap else 'ias37_provision_cents'} "
        "AS provision_cents FROM merchant_liability_results "
        "WHERE run_id = ?) SELECT sum(nead_cents) FILTER (WHERE rk <= 50), sum(nead_cents), "
        "sum(deposit_shortfall_cents) / 100, sum(provision_cents) / 100 FROM r",
        [rid],
    ).fetchone()
    trend = con.execute(
        "SELECT CASE WHEN month(write_off_date) <= 6 THEN 'H1 ' ELSE 'H2 ' END "
        "|| CAST(year(write_off_date) AS VARCHAR) AS half, min(write_off_date) AS start, reason, "
        "sum(amount_cents) / 100 AS eur FROM write_offs "
        "WHERE exposure_class = 'trade_receivables' GROUP BY 1, 3 ORDER BY 2",
    ).df()
    kpis = {
        "total_allowance_eur": total_allowance,
        "pnl_charge_eur": charge,
        "credit_loss_bps_of_volume": charge / volume * 1e4 if charge and volume else None,
        "allowance_to_write_offs": total_allowance / written if written else None,
        # no stages under US GAAP
        "stage2_share_capital": float(cap[0]) / float(cap[1])
        if cap and cap[1] and not gaap
        else None,
        "top50_share_net_merchant_exposure": float(liab[0]) / float(liab[1])
        if liab and liab[1]
        else None,
        "deposit_shortfall_eur": float(liab[2]) if liab and liab[2] is not None else None,
        "ias37_provision_eur": float(liab[3]) if liab and liab[3] is not None else None,
    }
    return {
        "basis": basis,
        "run": run,
        "kpis": kpis,
        "by_class": records(by_class),
        "write_off_trend": records(trend.drop(columns=["start"])),
    }


_MERCHANT_OF = {
    "trade_receivables": "(SELECT counterparty_id FROM receivables "
    "WHERE receivable_id = r.exposure_id)",
    "negative_balances_merchant": "(SELECT counterparty_id FROM receivables "
    "WHERE receivable_id = r.exposure_id)",
    "issuing_negative_balances": "(SELECT counterparty_id FROM receivables "
    "WHERE receivable_id = r.exposure_id)",
    "capital": "(SELECT merchant_id FROM capital_advances WHERE advance_id = r.exposure_id)",
    "undrawn_capital_offers": "(SELECT merchant_id FROM commitments "
    "WHERE commitment_id = r.exposure_id)",
    LIABILITY: "r.exposure_id",
}


def portfolio_ecl(
    con: Connection,
    run_id: str | None,
    exposure_class: str,
    stage: int | None = None,
    limit: int = 100,
    offset: int = 0,
    basis: str = "ifrs9",
) -> Json:
    table = "run_results_us_gaap" if check_basis(basis) else "run_results"
    if exposure_class == LIABILITY:  # economic on both bases
        table = "run_results"
    run = resolve_run(con, run_id)
    merchant = _MERCHANT_OF.get(exposure_class, "NULL")
    stage_sql = "" if stage is None else "AND r.stage = ?"
    params: list[Any] = [run["run_id"], exposure_class]
    if stage is not None:
        params.append(stage)
    rows = con.execute(
        f"SELECT r.exposure_id, r.stage, r.pd, r.lgd, r.ead_cents / 100 AS ead_eur, "
        f"r.ecl_cents / 100 AS ecl_eur, {merchant} AS merchant_id "
        f"FROM {table} r WHERE r.run_id = ? AND r.exposure_class = ? "
        f"AND r.scenario = 'weighted' {stage_sql} ORDER BY r.ecl_cents DESC LIMIT ? OFFSET ?",
        [*params, limit, offset],
    ).df()
    total = con.execute(
        f"SELECT count(*), sum(ecl_cents) / 100, sum(ead_cents) / 100 FROM {table} r "
        f"WHERE r.run_id = ? AND r.exposure_class = ? AND r.scenario = 'weighted' {stage_sql}",
        params,
    ).fetchone()
    names = _names(con, [m for m in rows["merchant_id"].dropna().astype(int).tolist()])
    rows["merchant_name"] = rows["merchant_id"].map(
        lambda m: names.get(int(m)) if pd.notna(m) else None
    )
    return {
        "run": run,
        "exposure_class": exposure_class,
        "basis": basis,
        "stage": stage,
        "count": int(total[0]) if total else 0,
        "ecl_eur": float(total[1] or 0) if total else 0.0,
        "ead_eur": float(total[2] or 0) if total else 0.0,
        "rows": records(rows),
    }


def _names(con: Connection, ids: list[int]) -> dict[int, str]:
    if not ids:
        return {}
    return {
        int(r[0]): str(r[1])
        for r in con.execute(
            "SELECT merchant_id, name FROM merchants WHERE list_contains(?, merchant_id)", [ids]
        ).fetchall()
    }


_LIAB_COLS = (
    "r.merchant_id, m.name, m.merchant_category, m.region, m.internal_rating, "
    "r.gead_cents / 100 AS gead_eur, r.nead_cents / 100 AS nead_eur, "
    "r.nead_severe_cents / 100 AS nead_severe_eur, r.el_cents / 100 AS el_eur, "
    "r.el_bps_of_volume, r.take_rate_bps, r.single_name_utilization, "
    "r.required_deposit_cents / 100 AS required_deposit_eur, r.deposit_cents / 100 AS "
    "deposit_eur, r.deposit_shortfall_cents / 100 AS deposit_shortfall_eur, "
    "r.ias37_provision_cents / 100 AS ias37_provision_eur, r.individually_assessed, "
    "CAST(r.flags AS VARCHAR) AS flags"
)


def merchant_liability_overview(con: Connection, run_id: str | None, limit: int = 50) -> Json:
    run = resolve_run(con, run_id)
    rid = run["run_id"]
    top = con.execute(
        f"SELECT {_LIAB_COLS} FROM merchant_liability_results r JOIN merchants m "
        "USING (merchant_id) WHERE r.run_id = ? ORDER BY r.nead_cents DESC LIMIT ?",
        [rid, limit],
    ).df()
    heat = con.execute(
        "SELECT m.merchant_category, m.region, sum(r.nead_cents) / 100 AS nead_eur, "
        "sum(r.el_cents) / 100 AS el_eur FROM merchant_liability_results r JOIN merchants m "
        "USING (merchant_id) WHERE r.run_id = ? GROUP BY 1, 2 ORDER BY 1, 2",
        [rid],
    ).df()
    shortfall = con.execute(
        f"SELECT {_LIAB_COLS} FROM merchant_liability_results r JOIN merchants m "
        "USING (merchant_id) WHERE r.run_id = ? AND r.deposit_shortfall_cents > 0 "
        "ORDER BY r.deposit_shortfall_cents DESC LIMIT 20",
        [rid],
    ).df()
    totals = con.execute(
        "SELECT sum(gead_cents) / 100, sum(nead_cents) / 100, sum(el_cents) / 100, "
        "sum(deposit_shortfall_cents) / 100, count(*) FROM merchant_liability_results "
        "WHERE run_id = ?",
        [rid],
    ).fetchone()
    for df in (top, shortfall):
        df["flags"] = df["flags"].map(json.loads)
    return {
        "run": run,
        "totals": dict(
            zip(
                ("gead_eur", "nead_eur", "el_eur", "deposit_shortfall_eur", "merchants"),
                [float(x or 0) for x in (totals or [])],
                strict=False,
            )
        ),
        "top": records(top),
        "heatmap": records(heat),
        "shortfall": records(shortfall),
    }


def merchant_detail(con: Connection, merchant_id: int, run_id: str | None) -> Json:
    run = resolve_run(con, run_id)
    rid = run["run_id"]
    info = records(
        con.execute(
            "SELECT merchant_id, name, pillar, region, merchant_category, risk_tier, size_tier, "
            "platform_partner, CAST(onboarding_date AS VARCHAR) AS onboarding_date, "
            "internal_rating, watchlist_flag, account_status, credit_event, take_rate_bps "
            "FROM merchants WHERE merchant_id = ?",
            [merchant_id],
        ).df()
    )
    if not info:
        raise LookupError(f"merchant {merchant_id} not found")
    liab = con.execute(
        f"SELECT {_LIAB_COLS}, r.horizon_days, r.pd_horizon, r.payables_cents / 100 AS "
        "payables_eur, r.guarantees_lc_cents / 100 AS guarantees_lc_eur, r.withheld_cents / 100 "
        "AS withheld_eur, r.probable_outflow FROM merchant_liability_results r JOIN merchants m "
        "USING (merchant_id) WHERE r.run_id = ? AND r.merchant_id = ?",
        [rid, merchant_id],
    ).df()
    if len(liab):
        liab["flags"] = liab["flags"].map(json.loads)
    methods = con.execute(
        "SELECT payment_method, undelivered_cents / 100 AS undelivered_eur, chargebacks_cents "
        "/ 100 AS chargebacks_eur, refunds_cents / 100 AS refunds_eur FROM "
        "merchant_liability_methods WHERE run_id = ? AND merchant_id = ? ORDER BY 1",
        [rid, merchant_id],
    ).df()
    exposures = []
    for cls, sql in _MERCHANT_OF.items():
        if cls == LIABILITY:
            continue
        df = con.execute(
            f"SELECT '{cls}' AS exposure_class, r.exposure_id, r.stage, r.ead_cents / 100 AS "
            f"ead_eur, r.ecl_cents / 100 AS ecl_eur, r.pd FROM run_results r WHERE r.run_id = ? "
            f"AND r.exposure_class = ? AND r.scenario = 'weighted' AND {sql} = ?",
            [rid, cls, merchant_id],
        ).df()
        exposures += records(df)
    history = con.execute(
        "SELECT CAST(u.reporting_date AS VARCHAR) AS reporting_date, r.run_id, r.pd_horizon, "
        "r.nead_cents / 100 AS nead_eur, r.el_cents / 100 AS el_eur FROM "
        "merchant_liability_results r JOIN runs u USING (run_id) WHERE r.merchant_id = ? "
        "AND u.status = 'succeeded' ORDER BY u.created_at",
        [merchant_id],
    ).df()
    write_offs = con.execute(
        "SELECT CAST(write_off_date AS VARCHAR) AS write_off_date, exposure_class, reason, "
        "amount_cents / 100 AS amount_eur FROM write_offs WHERE counterparty_type = 'merchant' "
        "AND counterparty_id = ? ORDER BY write_off_date",
        [merchant_id],
    ).df()
    return {
        "run": run,
        "merchant": info[0],
        "liability": records(liab)[0] if len(liab) else None,
        "methods": records(methods),
        "exposures": exposures,
        "pd_history": records(history),
        "write_offs": records(write_offs),
    }


def capital_staging(con: Connection, run_id: str | None) -> Json:
    run = resolve_run(con, run_id)
    rid, d = run["run_id"], run["reporting_date"]
    stages = con.execute(
        "SELECT stage, count(*) AS advances, sum(ead_cents) / 100 AS ead_eur, sum(ecl_cents) / "
        "100 AS ecl_eur, sum(ecl_cents) / nullif(sum(ead_cents), 0) AS coverage FROM run_results "
        "WHERE run_id = ? AND exposure_class = 'capital' AND scenario = 'weighted' "
        "GROUP BY 1 ORDER BY 1",
        [rid],
    ).df()
    pace = con.execute(
        "WITH w AS (SELECT a.advance_id, sum(r.collected_cents) AS c30, "
        "a.expected_daily_pace_cents * 30 AS e30 FROM capital_advances a JOIN capital_repayments "
        "r USING (advance_id) WHERE a.origination_date <= ?::DATE - 30 AND "
        "(a.closed_date IS NULL OR a.closed_date > ?::DATE) AND r.business_date <= ?::DATE "
        "AND r.business_date > ?::DATE - 30 GROUP BY a.advance_id, a.expected_daily_pace_cents) "
        "SELECT least(floor(c30 / e30 * 10) / 10, 1.5) AS pace_ratio, count(*) AS advances "
        "FROM w WHERE e30 > 0 GROUP BY 1 ORDER BY 1",
        [d, d, d, d],
    ).df()
    # cumulative written-off share of each origination quarter, by months on book; a curve
    # stops where the vintage's first month reaches the reporting date (it never falls)
    vintages = con.execute(
        "WITH a AS (SELECT advance_id, amount_cents + fee_cents AS total, origination_date, "
        "date_trunc('quarter', origination_date) AS vstart FROM capital_advances "
        "WHERE origination_date <= ?::DATE), "
        "v AS (SELECT vstart, sum(total) AS originated FROM a GROUP BY 1), "
        "w AS (SELECT a.vstart, date_diff('month', a.origination_date, x.write_off_date) AS m, "
        "x.amount_cents FROM write_offs x JOIN a ON a.advance_id = x.exposure_id "
        "WHERE x.exposure_class = 'capital' AND x.write_off_date <= ?::DATE), "
        "g AS (SELECT v.vstart, v.originated, unnest(range(1, 19)) AS mob FROM v) "
        "SELECT CAST(year(g.vstart) AS VARCHAR) || 'Q' || CAST(quarter(g.vstart) AS VARCHAR) "
        "AS vintage, g.mob AS months_on_book, coalesce(sum(w.amount_cents), 0) / g.originated "
        "AS cumulative_loss_rate FROM g LEFT JOIN w ON w.vstart = g.vstart AND w.m < g.mob "
        "WHERE g.vstart + to_months(CAST(g.mob AS INTEGER)) <= ?::DATE "
        "GROUP BY g.vstart, g.mob, g.originated ORDER BY g.vstart, g.mob",
        [d, d, d],
    ).df()
    return {
        "run": run,
        "stages": records(stages),
        "pace_distribution": records(pace),
        "vintages": records(vintages),
        "migration": capital_migration(con, rid),
    }


def capital_migration(con: Connection, run_id: str) -> Json | None:
    o = con.execute("SELECT opening_run_id FROM runs WHERE run_id = ?", [run_id]).fetchone()
    if not o or not o[0]:
        return None
    df = con.execute(
        "WITH a AS (SELECT exposure_id, stage, ead_cents FROM run_results WHERE run_id = ? AND "
        "exposure_class = 'capital' AND scenario = 'weighted'), b AS (SELECT exposure_id, stage, "
        "ead_cents FROM run_results WHERE run_id = ? AND exposure_class = 'capital' AND "
        "scenario = 'weighted') SELECT coalesce(CAST(a.stage AS VARCHAR), 'new') AS from_stage, "
        "coalesce(CAST(b.stage AS VARCHAR), 'closed') AS to_stage, count(*) AS advances "
        "FROM a FULL OUTER JOIN b USING (exposure_id) GROUP BY 1, 2 ORDER BY 1, 2",
        [o[0], run_id],
    ).df()
    return {"opening_run_id": o[0], "cells": records(df)}


def receivables_matrix(con: Connection, run_id: str | None) -> Json:
    run = resolve_run(con, run_id)
    rid, d = run["run_id"], run["reporting_date"]
    rows = con.execute(
        "WITH x AS (SELECT r.exposure_id, r.lgd, r.ead_cents, r.ecl_cents, m.size_tier, "
        "m.name, m.merchant_id, m.internal_rating, greatest(0, date_diff('day', v.due_date, "
        "?::DATE)) AS dpd FROM run_results r JOIN receivables v ON v.receivable_id = "
        "r.exposure_id JOIN merchants m ON m.merchant_id = v.counterparty_id WHERE r.run_id = ? "
        "AND r.exposure_class = 'trade_receivables' AND r.scenario = 'weighted') SELECT * FROM x",
        [d, rid],
    ).df()
    params = load_params(con, run["parameter_version"])
    rows["bucket"] = rows["dpd"].map(lambda x: aging_bucket(int(x), params))
    # collective rows carry LGD 1 (the matrix rate is a loss rate); individual rows do not
    collective = rows[rows["lgd"] == 1.0]
    individual = rows[rows["lgd"] < 1.0]
    matrix = (
        collective.groupby(["bucket", "size_tier"])
        .agg(
            balance_eur=("ead_cents", "sum"),
            ecl_eur=("ecl_cents", "sum"),
            invoices=("exposure_id", "count"),
        )
        .reset_index()
    )
    matrix["balance_eur"] /= 100
    matrix["ecl_eur"] /= 100
    matrix["loss_rate"] = matrix["ecl_eur"] / matrix["balance_eur"]
    names = (
        individual.groupby(["merchant_id", "name", "internal_rating"])
        .agg(
            balance_eur=("ead_cents", "sum"),
            ecl_eur=("ecl_cents", "sum"),
            invoices=("exposure_id", "count"),
            max_dpd=("dpd", "max"),
        )
        .reset_index()
        .sort_values("balance_eur", ascending=False)
    )
    names["balance_eur"] /= 100
    names["ecl_eur"] /= 100
    return {
        "run": run,
        "matrix": records(matrix),
        "individual": records(names),
        "totals": {
            "collective_balance_eur": float(collective["ead_cents"].sum()) / 100,
            "collective_ecl_eur": float(collective["ecl_cents"].sum()) / 100,
            "individual_balance_eur": float(individual["ead_cents"].sum()) / 100,
            "individual_ecl_eur": float(individual["ecl_cents"].sum()) / 100,
        },
    }


def counterparties(con: Connection, run_id: str | None) -> Json:
    run = resolve_run(con, run_id)
    rid = run["run_id"]
    df = con.execute(
        "WITH r AS (SELECT exposure_class, exposure_id, ead_cents, ecl_cents, stage FROM "
        "run_results WHERE run_id = ? AND scenario = 'weighted' AND exposure_class IN "
        "('cash_at_banks', 'settlement_receivables_fi')), "
        "k AS (SELECT CASE WHEN exposure_class = 'cash_at_banks' THEN exposure_id ELSE "
        "(SELECT counterparty_id FROM receivables WHERE receivable_id = r.exposure_id) END AS "
        "fi_id, exposure_class, ead_cents, ecl_cents, stage FROM r) "
        "SELECT f.fi_id, f.name, f.fi_type, f.country, f.rating, "
        "sum(ead_cents) FILTER (WHERE exposure_class = 'cash_at_banks') / 100 AS cash_eur, "
        "sum(ead_cents) FILTER (WHERE exposure_class = 'settlement_receivables_fi') / 100 AS "
        "settlement_eur, sum(ead_cents) / 100 AS exposure_eur, sum(ecl_cents) / 100 AS ecl_eur, "
        "max(stage) AS stage FROM k JOIN fi_counterparties f USING (fi_id) "
        "GROUP BY ALL ORDER BY exposure_eur DESC",
        [rid],
    ).df()
    total = float(df["exposure_eur"].sum()) or 1.0
    df["share"] = df["exposure_eur"] / total
    by_rating = (
        df.groupby("rating")
        .agg(
            exposure_eur=("exposure_eur", "sum"),
            ecl_eur=("ecl_eur", "sum"),
            counterparties=("fi_id", "count"),
        )
        .reset_index()
    )
    return {"run": run, "counterparties": records(df), "by_rating": records(by_rating)}


def movement_report(con: Connection, run_id: str | None, exposure_class: str = "capital") -> Json:
    run = resolve_run(con, run_id)
    rid = run["run_id"]
    if not run["opening_run_id"]:
        return {"run": run, "movement": [], "by_stage": [], "reconciliation": []}
    return {
        "run": run,
        "movement": records(movement_table(con, rid)),
        "by_stage": records(stage_movement_table(con, rid, exposure_class)),
        "stage_class": exposure_class,
        "reconciliation": records(reconciliation_table(con, rid)),
    }


def stress_overview(con: Connection, run_id: str | None) -> Json:
    run = resolve_run(con, run_id)
    return {"run": run, "by_scenario": records(scenario_summary(con, run["run_id"]))}


def single_name_failure(con: Connection, run_id: str | None, merchant_id: int) -> Json:
    """'Fail merchant X': loss if it defaults now = downturn LGD x severe net exposure,
    against the expected loss the run carries for it."""
    run = resolve_run(con, run_id)
    params = load_params(con, run["parameter_version"])
    lgd = float(params.get("lgd")["merchant_unsecured"]["downturn"])
    row = con.execute(
        "SELECT m.name, r.nead_cents / 100, r.nead_severe_cents / 100, r.el_cents / 100 FROM "
        "merchant_liability_results r JOIN merchants m USING (merchant_id) WHERE r.run_id = ? "
        "AND r.merchant_id = ?",
        [run["run_id"], merchant_id],
    ).fetchone()
    if row is None:
        raise LookupError(f"merchant {merchant_id} has no liability result in this run")
    trade = _one(
        con,
        "SELECT sum(r.ead_cents) / 100 FROM run_results r JOIN receivables v ON "
        "v.receivable_id = r.exposure_id WHERE r.run_id = ? AND r.scenario = 'weighted' AND "
        "r.exposure_class = 'trade_receivables' AND v.counterparty_id = ?",
        [run["run_id"], merchant_id],
    )
    return {
        "run": run,
        "merchant_id": merchant_id,
        "name": row[0],
        "nead_eur": float(row[1]),
        "nead_severe_eur": float(row[2]),
        "expected_loss_eur": float(row[3]),
        "downturn_lgd": lgd,
        "loss_if_fails_eur": lgd * float(row[2]),
        "trade_receivables_at_risk_eur": trade or 0.0,
    }


def monitoring(con: Connection, run_id: str | None) -> Json:
    run = resolve_run(con, run_id)
    rid = run["run_id"]
    checks = [
        (
            "Run results present for every IFRS 9 class",
            _one(
                con,
                "SELECT count(DISTINCT exposure_class) FROM run_results WHERE run_id = ? AND "
                "list_contains(?, exposure_class)",
                [rid, list(IFRS9_CLASSES)],
            )
            == len(IFRS9_CLASSES),
        ),
        (
            "No negative exposure or ECL",
            _one(
                con,
                "SELECT count(*) FROM run_results WHERE run_id = ? AND (ead_cents < 0 OR "
                "ecl_cents < 0)",
                [rid],
            )
            == 0,
        ),
        (
            "Every exposure has four scenarios and a weighted row",
            _one(
                con,
                "SELECT count(*) FROM (SELECT exposure_class, exposure_id FROM run_results "
                "WHERE run_id = ? GROUP BY ALL HAVING count(*) <> 5)",
                [rid],
            )
            == 0,
        ),
        (
            "P&L identity reconciled",
            _one(
                con,
                "SELECT count(*) FROM reconciliations WHERE closing_run_id = ? AND status "
                "<> 'reconciled'",
                [rid],
            )
            == 0
            if run["opening_run_id"]
            else None,
        ),
    ]
    report = monitoring_report(con, rid) if run["opening_run_id"] else None
    return {
        "run": run,
        "checks": [{"check": c, "passed": p} for c, p in checks],
        "report": report,
        "note": None
        if report
        else "Discrimination, calibration, stability and the loss "
        "backtest need a closing run with an opening run (`make close`).",
    }


def as_date(s: str | None) -> date | None:
    return None if s is None else date.fromisoformat(s)


# What drives the US GAAP difference per class (docs/ecl-concept.md, US GAAP basis).
US_GAAP_DRIVER = {
    "capital": "Lifetime for every advance (no stage 1); reversion after the forecast period",
    "issuing_negative_balances": "Lifetime for every balance (no stage 1)",
    "undrawn_capital_offers": "Unconditionally cancellable: no allowance",
    "cash_at_banks": "No low-credit-risk exemption: contractual life; central banks zero-loss",
    "trade_receivables": "None: already lifetime (simplified approach)",
    "settlement_receivables_fi": "None: already lifetime to settlement",
    "negative_balances_merchant": "None: already lifetime",
}


def _model_by_class(con: Connection, table: str, run_id: str) -> dict[str, int]:
    rows = con.execute(
        f"SELECT exposure_class, sum(ecl_cents) FROM {table} "
        "WHERE run_id = ? AND scenario = 'weighted' GROUP BY 1",
        [run_id],
    ).fetchall()
    return {str(c): int(v) for c, v in rows}


def us_gaap_charge(con: Connection, run: Json) -> Json | None:
    """The period's P&L charge on both bases. Overlays, write-offs and recoveries are the same,
    so the US GAAP charge is the IFRS 9 charge plus the change in the model allowance gap
    (US GAAP - IFRS 9) between the opening and closing runs. None without an opening run or
    without US GAAP results for it."""
    rid, opening = run["run_id"], run.get("opening_run_id")
    if not opening:
        return None
    gaap, gaap_open = (_model_by_class(con, "run_results_us_gaap", r) for r in (rid, opening))
    rec = con.execute(
        "SELECT sum(pnl_charge_cents), sum(write_offs_cents), sum(recoveries_cents) "
        "FROM reconciliations WHERE closing_run_id = ?",
        [rid],
    ).fetchone()
    if not (gaap and gaap_open and rec and rec[0] is not None):
        return None
    ifrs, ifrs_open = (_model_by_class(con, "run_results", r) for r in (rid, opening))
    shift = sum(gaap.get(c, 0) - ifrs.get(c, 0) for c in IFRS9_CLASSES) - sum(
        gaap_open.get(c, 0) - ifrs_open.get(c, 0) for c in IFRS9_CLASSES
    )
    return {
        "opening_date": run.get("opening_date"),
        "ifrs9_eur": int(rec[0]) / 100,
        "us_gaap_eur": (int(rec[0]) + shift) / 100,
        "write_offs_eur": int(rec[1]) / 100,
        "recoveries_eur": int(rec[2]) / 100,
        "opening_ifrs9_eur": sum(ifrs_open.get(c, 0) for c in IFRS9_CLASSES) / 100,
        "opening_us_gaap_eur": sum(gaap_open.get(c, 0) for c in IFRS9_CLASSES) / 100,
    }


def us_gaap_comparison(con: Connection, run_id: str | None) -> Json:
    """IFRS 9 against US GAAP (CECL) for one run: allowance by class, the P&L charge on each
    basis, the Capital book by IFRS 9 stage, and the IAS 37 provision against the ASC 450
    accrual. Overlays, write-offs and recoveries are the same on both bases."""
    run = resolve_run(con, run_id)
    rid = run["run_id"]
    gaap = _model_by_class(con, "run_results_us_gaap", rid)
    if not gaap:
        return {"run": run, "available": False}
    ifrs = _model_by_class(con, "run_results", rid)
    overlay = {
        str(c): int(v)
        for c, v in con.execute(
            "SELECT exposure_class, sum(amount_cents) FROM run_overlays WHERE run_id = ? "
            "GROUP BY 1",
            [rid],
        ).fetchall()
    }
    by_class: list[Json] = []
    for cls in IFRS9_CLASSES:
        i, g, o = ifrs.get(cls, 0), gaap.get(cls, 0), overlay.get(cls, 0)
        by_class.append(
            {
                "exposure_class": cls,
                "ifrs9_eur": (i + o) / 100,
                "us_gaap_eur": (g + o) / 100,
                "difference_eur": (g - i) / 100,
                "overlay_eur": o / 100,
                "driver": US_GAAP_DRIVER.get(cls, ""),
            }
        )
    totals = {
        "ifrs9_eur": sum(r["ifrs9_eur"] for r in by_class),
        "us_gaap_eur": sum(r["us_gaap_eur"] for r in by_class),
    }
    totals["difference_eur"] = totals["us_gaap_eur"] - totals["ifrs9_eur"]

    charge = us_gaap_charge(con, run)

    capital = con.execute(
        "SELECT i.stage AS ifrs9_stage, count(*) AS advances, sum(i.ead_cents) / 100 AS ead_eur, "
        "sum(i.ecl_cents) / 100 AS ifrs9_eur, sum(g.ecl_cents) / 100 AS us_gaap_eur "
        "FROM run_results i JOIN run_results_us_gaap g USING (run_id, exposure_class, "
        "exposure_id, scenario) WHERE i.run_id = ? AND i.exposure_class = 'capital' "
        "AND i.scenario = 'weighted' GROUP BY 1 ORDER BY 1",
        [rid],
    ).df()
    liab = con.execute(
        "SELECT count(*) FILTER (WHERE ias37_provision_cents > 0), "
        "sum(ias37_provision_cents) / 100, count(*) FILTER (WHERE asc450_accrual_cents > 0), "
        "sum(asc450_accrual_cents) / 100 FROM merchant_liability_results WHERE run_id = ?",
        [rid],
    ).fetchone()
    names = con.execute(
        "SELECT r.merchant_id, m.name, m.credit_event, "
        "r.ias37_provision_cents / 100 AS ias37_provision_eur, "
        "r.asc450_accrual_cents / 100 AS asc450_accrual_eur FROM merchant_liability_results r "
        f"JOIN {merchants_as_of(as_date(run['reporting_date']) or date.today())} m "
        "USING (merchant_id) WHERE r.run_id = ? AND "
        "(r.ias37_provision_cents > 0 OR r.asc450_accrual_cents > 0) "
        "ORDER BY r.ias37_provision_cents DESC LIMIT 20",
        [rid],
    ).df()
    return {
        "run": run,
        "available": True,
        "by_class": by_class,
        "totals": totals,
        "charge": charge,
        "capital_by_stage": records(capital),
        "liability": {
            "ias37_merchants": int(liab[0]) if liab else 0,
            "ias37_provision_eur": float(liab[1]) if liab and liab[1] is not None else 0.0,
            "asc450_merchants": int(liab[2]) if liab else 0,
            "asc450_accrual_eur": float(liab[3]) if liab and liab[3] is not None else 0.0,
            "names": records(names),
        },
        "settings": load_params(con, run["parameter_version"]).get("us_gaap"),
    }
