"""Execute an ECL run on the stored data and persist it (`make ecl`).

A run is written once, in one transaction, with its parameter version and hash
and the data snapshot it used. Re-running creates a new run_id.
"""

from __future__ import annotations

import argparse
import json
import uuid
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Any

import pandas as pd

from db import overlays as overlay_register
from db import parameters, reconciliation
from db.audit import audit
from db.store import DEFAULT_DB, Connection, connect, insert_df
from engine.capital import EXPOSURE_CLASS as CAPITAL
from engine.capital import Advance, RepaymentHistory, capital_ecl
from engine.commitments import EXPOSURE_CLASS as OFFERS
from engine.commitments import CapitalOffer, commitment_ecl
from engine.counterparty import CASH, FiExposure, counterparty_ecl
from engine.ecl import ResultRow, result_rows
from engine.issuing import EXPOSURE_CLASS as ISSUING
from engine.issuing import NegativeBalance, issuing_ecl
from engine.merchant_liability import EXPOSURE_CLASS as LIABILITY
from engine.merchant_liability import (
    EarlyWarningInputs,
    MerchantExposure,
    MerchantLiability,
    MethodStats,
    portfolio_liability,
)
from engine.movement import Reconciliation, ReconciliationError
from engine.negative_balances import EXPOSURE_CLASS as NEGATIVE
from engine.negative_balances import negative_balance_ecl
from engine.overlays import AppliedOverlay, apply_overlays, overlay_totals
from engine.params import ParameterSet
from engine.receivables import EXPOSURE_CLASS as TRADE
from engine.receivables import Receivable, aging_bucket, trade_receivables_ecl
from engine.scenarios import MacroPaths, PdShifter
from engine.sensitivity import ScenarioRow, sensitivities
from engine.us_gaap import (
    CARRY_OVER,
    asc450_accrual_cents,
    capital_us_gaap,
    carry_over,
    cash_us_gaap,
    issuing_us_gaap,
    offers_us_gaap,
)

RUN_CLASSES = (
    "trade_receivables",
    "settlement_receivables_fi",
    "cash_at_banks",
    "capital",
    "issuing_negative_balances",
    "undrawn_capital_offers",
    "negative_balances_merchant",
    "merchant_liability_economic",
)
# Classes that make up the IFRS 9 allowance. Merchant liability is economic (IAS 37 aside).
IFRS9_CLASSES = tuple(c for c in RUN_CLASSES if c != LIABILITY)


@dataclass
class RunOutput:
    results: list[ResultRow]
    liability: list[MerchantLiability]
    overlays: list[AppliedOverlay]
    us_gaap: list[ResultRow] = field(default_factory=list)  # CECL rows (engine/us_gaap.py)


def load_params(con: Connection, version: str) -> ParameterSet:
    return parameters.load(con, version)


def load_macro(con: Connection) -> MacroPaths:
    rows = con.execute(
        "SELECT scenario, region, quarter, gdp_growth, unemployment, consumer_spending, "
        "insolvency_rate, airline_index, travel_index, retail_index FROM macro_scenarios "
        "ORDER BY scenario, region, quarter"
    ).fetchall()
    paths: dict[tuple[str, str], list[dict[str, Decimal]]] = {}
    keys = (
        "gdp_growth",
        "unemployment",
        "consumer_spending",
        "insolvency_rate",
        "airline_index",
        "travel_index",
        "retail_index",
    )
    for r in rows:
        paths.setdefault((r[0], r[1]), []).append(
            {k: Decimal(str(v)) for k, v in zip(keys, r[3:], strict=True)}
        )
    return MacroPaths(paths)


def latest_snapshot(con: Connection) -> tuple[str, date]:
    row = con.execute(
        "SELECT snapshot_id, reporting_date FROM data_snapshots ORDER BY created_at DESC LIMIT 1"
    ).fetchone()
    if row is None:
        raise LookupError("no data snapshot: run `make seed` first")
    return str(row[0]), row[1]


def merchants_as_of(d: date) -> str:
    """Merchants with the states that had taken effect by date d (status, watchlist and
    credit events dated later are not visible to a run as of d)."""
    lit = f"DATE '{d.isoformat()}'"
    return (
        "(SELECT * REPLACE ("
        f"CASE WHEN account_status <> 'active' AND status_date > {lit} THEN 'active' "
        "ELSE account_status END AS account_status, "
        f"watchlist_flag AND coalesce(watchlist_date <= {lit}, TRUE) AS watchlist_flag, "
        f"CASE WHEN credit_event_date IS NULL OR credit_event_date <= {lit} THEN credit_event "
        "END AS credit_event) FROM merchants)"
    )


def receivable_open(d: date, alias: str = "r") -> str:
    lit = f"DATE '{d.isoformat()}'"
    return (
        f"{alias}.invoice_date <= {lit} AND ({alias}.settled_date IS NULL OR "
        f"{alias}.settled_date > {lit}) AND ({alias}.written_off_date IS NULL OR "
        f"{alias}.written_off_date > {lit})"
    )


def _dpd(d: date) -> str:
    return f"greatest(0, date_diff('day', r.due_date, DATE '{d.isoformat()}'))"


def load_trade_receivables(con: Connection, d: date, params: ParameterSet) -> list[Receivable]:
    rows = con.execute(
        f"SELECT r.receivable_id, r.counterparty_id, r.amount_cents, {_dpd(d)}, "
        "m.size_tier, m.internal_rating, m.account_status, m.watchlist_flag, "
        "m.region, m.merchant_category "
        f"FROM receivables r JOIN {merchants_as_of(d)} m ON m.merchant_id = r.counterparty_id "
        f"WHERE r.receivable_type = 'trade' AND {receivable_open(d)} ORDER BY r.receivable_id"
    ).fetchall()
    return [Receivable(r[0], r[1], r[2], r[3], aging_bucket(r[3], params), *r[4:]) for r in rows]


def load_fi_exposures(con: Connection, d: date) -> list[FiExposure]:
    cash = con.execute(
        "SELECT f.fi_id, f.fi_id, 'cash', f.fi_type, f.rating, b.balance_cents, 0 "
        "FROM fi_counterparties f JOIN fi_balances b USING (fi_id) "
        "WHERE f.fi_type IN ('central_bank', 'commercial_bank') AND b.as_of_date = ? "
        "ORDER BY f.fi_id",
        [d],
    ).fetchall()
    if not cash:
        raise LookupError(f"no cash balances recorded for {d}")
    settlement = con.execute(
        "SELECT r.receivable_id, f.fi_id, 'settlement', f.fi_type, f.rating, r.amount_cents, "
        "date_diff('day', ?::DATE, r.due_date) "
        "FROM receivables r JOIN fi_counterparties f ON f.fi_id = r.counterparty_id "
        "WHERE r.receivable_type = 'settlement' AND r.counterparty_type = 'financial_institution' "
        f"AND {receivable_open(d)} ORDER BY r.receivable_id",
        [d],
    ).fetchall()
    return [FiExposure(*row) for row in [*cash, *settlement]]


def load_capital(con: Connection, d: date) -> list[tuple[Advance, RepaymentHistory]]:
    """Advances outstanding on d: originated by d and not yet closed; history up to d."""
    alive = "a.origination_date <= ? AND (a.closed_date IS NULL OR a.closed_date > ?)"
    adv = con.execute(
        "SELECT a.advance_id, a.merchant_id, a.amount_cents, a.fee_cents, a.origination_date, "
        "a.expected_daily_pace_cents, a.expected_term_days, m.internal_rating, "
        "a.origination_rating, m.watchlist_flag, m.account_status, m.credit_event, "
        "m.region, m.merchant_category "
        f"FROM capital_advances a JOIN {merchants_as_of(d)} m USING (merchant_id) "
        f"WHERE {alive} ORDER BY a.advance_id",
        [d, d],
    ).fetchall()
    rep = con.execute(
        "SELECT r.advance_id, r.business_date, r.collected_cents, r.sales_cents "
        "FROM capital_repayments r JOIN capital_advances a USING (advance_id) "
        f"WHERE {alive} AND r.business_date <= ? ORDER BY r.advance_id, r.business_date",
        [d, d, d],
    ).df()
    groups = {int(str(k)): g for k, g in rep.groupby("advance_id", sort=False)}
    out = []
    for row in adv:
        a = Advance(*row)
        g = groups.get(a.advance_id)
        hist = (
            RepaymentHistory([], [], [])
            if g is None
            else RepaymentHistory(
                [x.date() for x in g["business_date"]],
                g["collected_cents"].tolist(),
                g["sales_cents"].tolist(),
            )
        )
        out.append((a, hist))
    return out


def load_negative_balances(con: Connection, d: date, product: str) -> list[NegativeBalance]:
    rows = con.execute(
        f"SELECT r.receivable_id, r.counterparty_id, r.amount_cents, {_dpd(d)}, "
        "m.internal_rating, m.watchlist_flag, m.account_status, m.credit_event, "
        "m.region, m.merchant_category "
        f"FROM receivables r JOIN {merchants_as_of(d)} m ON m.merchant_id = r.counterparty_id "
        f"WHERE r.receivable_type = 'negative_balance' AND r.product = ? AND {receivable_open(d)} "
        "ORDER BY r.receivable_id",
        [product],
    ).fetchall()
    return [NegativeBalance(*row) for row in rows]


def _dec(x: object) -> Decimal:
    return Decimal(0) if x is None else Decimal(str(x))


def load_merchant_exposures(
    con: Connection, reporting_date: date, params: ParameterSet
) -> list[MerchantExposure]:
    """Per merchant x payment method volume and dispute rates, plus coverage and
    early-warning windows (window lengths from model parameters)."""
    lookback = int(params.get("merchant_liability")["volume_lookback_days"])
    ew = params.get("early_warning")
    recent, prior = int(ew["recent_days"]), int(ew["prior_days"])
    stats = con.execute(
        """
        WITH d AS (
            SELECT *, date_diff('day', business_date, ?::DATE) AS k
            FROM merchant_daily WHERE business_date <= ?::DATE
        )
        SELECT merchant_id, payment_method,
               sum(volume_cents) FILTER (WHERE k < ?) / ? AS avg_daily_volume,
               sum(chargebacks_cents) / nullif(sum(volume_cents), 0) AS cb_rate,
               sum(refunds_cents) / nullif(sum(volume_cents), 0) AS rf_rate,
               max(fulfilment_days) AS fulfil,
               sum(settlement_cents) FILTER (WHERE k < ?) / ? AS avg_daily_settlement,
               sum(volume_cents) FILTER (WHERE k < ?) AS vol_recent,
               sum(volume_cents) FILTER (WHERE k >= ? AND k < ?) AS vol_prior,
               sum(chargebacks_cents) FILTER (WHERE k < ?) AS cb_recent,
               sum(chargebacks_cents) FILTER (WHERE k >= ? AND k < ?) AS cb_prior,
               sum(fulfilment_days * volume_cents) FILTER (WHERE k < ?) AS ful_recent,
               sum(fulfilment_days * volume_cents) FILTER (WHERE k >= ? AND k < ?) AS ful_prior
        FROM d GROUP BY 1, 2 ORDER BY 1, 2
        """,
        [
            reporting_date,
            reporting_date,
            lookback,
            lookback,
            lookback,
            lookback,
            recent,
            recent,
            recent + prior,
            recent,
            recent,
            recent + prior,
            recent,
            recent,
            recent + prior,
        ],
    ).df()
    merchants = con.execute(
        "SELECT m.merchant_id, m.merchant_category, m.risk_tier, m.internal_rating, "
        "m.take_rate_bps, m.watchlist_flag, m.credit_event, c.payables_held_cents, "
        "c.deposit_cents, c.guarantees_cents, c.letters_of_credit_cents, "
        "coalesce(n.max_dpd, 0), m.region "
        f"FROM {merchants_as_of(reporting_date)} m JOIN coverage c USING (merchant_id) LEFT JOIN ("
        f"  SELECT counterparty_id AS merchant_id, max({_dpd(reporting_date)}) AS max_dpd "
        "  FROM receivables r WHERE receivable_type = 'negative_balance' "
        f"  AND {receivable_open(reporting_date)} GROUP BY 1) n USING (merchant_id) "
        "ORDER BY m.merchant_id"
    ).fetchall()
    by_merchant = {int(str(k)): g for k, g in stats.groupby("merchant_id", sort=False)}
    out = []
    for row in merchants:
        g = by_merchant.get(int(row[0]))
        if g is None:
            continue
        records: list[dict[Any, Any]] = g.fillna(0).to_dict("records")
        methods = [
            MethodStats(
                str(r["payment_method"]),
                int(round(float(r["avg_daily_volume"]))),
                _dec(round(float(r["cb_rate"]), 12)),
                _dec(round(float(r["rf_rate"]), 12)),
                int(r["fulfil"]),
            )
            for r in records
        ]
        tot = g.sum(numeric_only=True)
        vol_r, vol_p = float(tot.vol_recent), float(tot.vol_prior)
        ew_in = EarlyWarningInputs(
            volume_recent_daily=_dec(round(vol_r / recent, 2)),
            volume_prior_daily=_dec(round(vol_p / prior, 2)),
            chargeback_ratio_recent=_dec(round(float(tot.cb_recent) / vol_r, 12))
            if vol_r
            else Decimal(0),
            chargeback_ratio_prior=_dec(round(float(tot.cb_prior) / vol_p, 12))
            if vol_p
            else Decimal(0),
            fulfilment_recent=_dec(round(float(tot.ful_recent) / vol_r, 6))
            if vol_r
            else Decimal(0),
            fulfilment_prior=_dec(round(float(tot.ful_prior) / vol_p, 6)) if vol_p else Decimal(0),
            negative_balance_days=int(row[11]),
        )
        out.append(
            MerchantExposure(
                merchant_id=int(row[0]),
                merchant_category=row[1],
                risk_tier=row[2],
                internal_rating=int(row[3]),
                take_rate_bps=_dec(round(float(row[4]), 6)),
                watchlist=bool(row[5]),
                credit_event=row[6],
                methods=methods,
                avg_daily_settlement_cents=int(round(float(tot.avg_daily_settlement))),
                payables_held_cents=int(row[7]),
                deposit_cents=int(row[8]),
                guarantees_cents=int(row[9]),
                letters_of_credit_cents=int(row[10]),
                early_warning=ew_in,
                region=row[12],
            )
        )
    return out


def load_offers(con: Connection, reporting_date: date) -> list[CapitalOffer]:
    rows = con.execute(
        "SELECT c.commitment_id, c.merchant_id, c.notional_cents, CAST(c.ccf AS VARCHAR), "
        "m.internal_rating, m.watchlist_flag, m.account_status, m.credit_event, "
        "m.region, m.merchant_category "
        f"FROM commitments c JOIN {merchants_as_of(reporting_date)} m USING (merchant_id) "
        "WHERE c.commitment_type = 'undrawn_capital_offer' AND c.issue_date <= ? "
        "AND c.expiry_date > ? ORDER BY c.commitment_id",
        [reporting_date, reporting_date],
    ).fetchall()
    return [CapitalOffer(r[0], r[1], r[2], Decimal(r[3]), *r[4:]) for r in rows]


def compute(
    con: Connection,
    params: ParameterSet,
    reporting_date: date,
    with_liability: bool = True,
    macro: MacroPaths | None = None,
    overlays: list[AppliedOverlay] | None = None,
) -> RunOutput:
    """Value every exposure as of `reporting_date`. Merchant liability (economic view)
    needs daily volume up to that date, so it is only computed when asked for."""
    d = reporting_date
    rows: list[ResultRow] = []
    shifter = PdShifter(params, macro if macro is not None else load_macro(con))
    fi, capital = load_fi_exposures(con, d), load_capital(con, d)
    issuing, offers = load_negative_balances(con, d, "issuing"), load_offers(con, d)
    for r in trade_receivables_ecl(load_trade_receivables(con, d, params), params, shifter):
        rows += result_rows(
            TRADE, r.receivable.receivable_id, r.receivable.amount_cents, r.stage, r.result
        )
    for f in counterparty_ecl(fi, params):
        rows += result_rows(
            f.exposure_class, f.exposure.exposure_id, f.exposure.amount_cents, f.stage, f.result
        )
    for c in capital_ecl(capital, d, params, shifter):
        rows += result_rows(
            CAPITAL, c.advance.advance_id, max(0, c.signals.outstanding_cents), c.stage, c.result
        )
    for i in issuing_ecl(issuing, params, shifter):
        rows += result_rows(
            ISSUING, i.balance.receivable_id, i.balance.amount_cents, i.stage, i.result
        )
    offer_results = commitment_ecl(offers, params, shifter)
    for o in offer_results:
        rows += result_rows(OFFERS, o.offer.commitment_id, o.ead_cents, o.stage, o.result)
    for n in negative_balance_ecl(load_negative_balances(con, d, "acquiring"), params, shifter):
        rows += result_rows(
            NEGATIVE, n.balance.receivable_id, n.balance.amount_cents, n.stage, n.result
        )
    liability: list[MerchantLiability] = []
    if with_liability:
        liability = portfolio_liability(load_merchant_exposures(con, d, params), params, shifter)
        for m in liability:
            rows += result_rows(
                LIABILITY, m.exposure.merchant_id, m.waterfalls["base"].nead_cents, None, m.el
            )
    # a reproduction passes the overlays the original run applied (the register may have moved on)
    applied = (
        overlays if overlays is not None else apply_overlays(overlay_register.list_all(con), d)
    )
    gaap: list[ResultRow] = []
    if params.has("us_gaap"):  # parameter sets from before the US GAAP basis have none
        gaap = [carry_over(r) for r in rows if r.exposure_class in CARRY_OVER]
        for f2 in cash_us_gaap(fi, params):
            gaap += result_rows(
                CASH, f2.exposure.exposure_id, f2.exposure.amount_cents, None, f2.result
            )
        for c2 in capital_us_gaap(capital, d, params, shifter):
            gaap += result_rows(
                CAPITAL,
                c2.advance.advance_id,
                max(0, c2.signals.outstanding_cents),
                3 if c2.stage == 3 else None,
                c2.result,
            )
        for i2 in issuing_us_gaap(issuing, params, shifter):
            gaap += result_rows(
                ISSUING,
                i2.balance.receivable_id,
                i2.balance.amount_cents,
                3 if i2.stage == 3 else None,
                i2.result,
            )
        for o2 in offers_us_gaap(
            offers, [o.ead_cents for o in offer_results], [o.result for o in offer_results], params
        ):
            gaap += result_rows(OFFERS, o2.offer.commitment_id, o2.ead_cents, None, o2.result)
    return RunOutput(rows, liability, applied, gaap)


def liability_frames(
    run_id: str, liability: list[MerchantLiability], params: ParameterSet
) -> tuple[pd.DataFrame, pd.DataFrame]:
    res, meth = [], []
    for m in liability:
        w, sev = m.waterfalls["base"], m.waterfalls["severe"]
        res.append(
            {
                "run_id": run_id,
                "merchant_id": m.exposure.merchant_id,
                "horizon_days": m.horizon_days,
                "pd_horizon": float(m.pd_horizon),
                "gead_cents": w.gead_cents,
                "payables_cents": w.payables_cents,
                "deposit_cents": w.deposit_cents,
                "guarantees_lc_cents": w.guarantees_lc_cents,
                "withheld_cents": w.withheld_cents,
                "nead_cents": w.nead_cents,
                "nead_severe_cents": sev.nead_cents,
                "el_cents": m.el.ecl_cents,
                "el_bps_of_volume": float(m.el_bps_of_volume),
                "take_rate_bps": float(m.exposure.take_rate_bps),
                "required_deposit_cents": m.required_deposit_cents,
                "deposit_shortfall_cents": m.deposit_shortfall_cents,
                "single_name_utilization": float(m.single_name_utilization),
                "individually_assessed": m.individually_assessed,
                "probable_outflow": m.probable_outflow,
                "ias37_provision_cents": m.ias37_provision_cents,
                "asc450_accrual_cents": asc450_accrual_cents(m, params)
                if params.has("us_gaap")
                else None,
                "flags": json.dumps(list(m.flags)),
            }
        )
        meth += [
            {
                "run_id": run_id,
                "merchant_id": m.exposure.merchant_id,
                "payment_method": g.payment_method,
                "undelivered_cents": g.undelivered_cents,
                "chargebacks_cents": g.chargebacks_cents,
                "refunds_cents": g.refunds_cents,
            }
            for g in m.methods["base"]
        ]
    return pd.DataFrame(res), pd.DataFrame(meth)


def execute_run(
    con: Connection,
    version: str = "v1",
    created_by: str = "system",
    as_of: date | None = None,
    opening_run_id: str | None = None,
) -> str:
    """Value the book as of `as_of` (default: the data snapshot's reporting date) and store
    an immutable run. With `opening_run_id`, also build the allowance movement and check the
    P&L identity; if it does not reconcile to zero the run is stored as 'blocked' and
    ReconciliationError is raised."""
    params = load_params(con, version)
    snapshot_id, snapshot_date = latest_snapshot(con)
    reporting_date = as_of or snapshot_date
    if reporting_date > snapshot_date:
        raise ValueError(f"no data after the snapshot date {snapshot_date}")
    run_id = f"run-{datetime.now(UTC):%Y%m%dT%H%M%S}-{uuid.uuid4().hex[:8]}"
    meta: dict[str, Any] = {
        "run_id": run_id,
        "reporting_date": reporting_date,
        "parameter_version": version,
        "parameter_hash": params.hash(),
        "snapshot_id": snapshot_id,
        "scenario_set": json.dumps(params.scenario_weights(), default=str),
        "created_by": created_by,
        "created_at": datetime.now(UTC),
        "opening_run_id": opening_run_id,
    }

    def store_run(status: str, message: str) -> pd.DataFrame:
        return pd.DataFrame(
            [{**meta, "status": status, "finished_at": datetime.now(UTC), "message": message}]
        )

    movement: tuple[pd.DataFrame, pd.DataFrame] | None = None
    broken: list[Reconciliation] = []
    try:
        output = compute(
            con, params, reporting_date, with_liability=reporting_date == snapshot_date
        )
        if opening_run_id is not None:
            _, opening_version, opening_hash = reconciliation.run_meta(con, opening_run_id)
            bridge = None
            if opening_hash != params.hash():  # split model and scenario changes out
                bridge = compute(
                    con, load_params(con, opening_version), reporting_date, with_liability=False
                ).results
            closing_overlays = overlay_totals(output.overlays)
            lines, recs = reconciliation.build(
                con,
                opening_run_id,
                reporting_date,
                output.results,
                closing_overlays,
                IFRS9_CLASSES,
                bridge,
            )
            movement = reconciliation.frames(run_id, opening_run_id, lines, recs)
            broken = [r for r in recs if not r.reconciled]
    except Exception as exc:
        insert_df(con, "runs", store_run("failed", repr(exc)))
        raise
    rows = output.results
    sens = run_sensitivities(run_id, rows, params)
    results = pd.DataFrame([r.__dict__ for r in rows])
    results.insert(0, "run_id", run_id)
    liab, liab_methods = liability_frames(run_id, output.liability, params)
    status = "blocked" if broken else "succeeded"
    message = (
        "; ".join(
            f"{r.exposure_class}: identity difference {r.identity_difference_cents} cents"
            for r in broken
        )
        if broken
        else f"{len(rows)} result rows"
    )
    con.execute("BEGIN TRANSACTION")
    try:
        insert_df(con, "runs", store_run(status, message))
        insert_df(con, "run_results", results)
        if output.us_gaap:
            gaap = pd.DataFrame([r.__dict__ for r in output.us_gaap])
            gaap.insert(0, "run_id", run_id)
            insert_df(con, "run_results_us_gaap", gaap)
        insert_df(con, "run_sensitivities", sens)
        if len(liab):
            insert_df(con, "merchant_liability_results", liab)
            insert_df(con, "merchant_liability_methods", liab_methods)
        if output.overlays:
            insert_df(
                con,
                "run_overlays",
                pd.DataFrame([{"run_id": run_id, **o.__dict__} for o in output.overlays]),
            )
        if movement is not None:
            insert_df(con, "allowance_movements", movement[0])
            insert_df(con, "reconciliations", movement[1])
        audit(
            con,
            created_by,
            "run.create",
            "run",
            run_id,
            None,
            {
                "status": status,
                "reporting_date": reporting_date,
                "parameter_version": version,
                "parameter_hash": params.hash(),
                "snapshot_id": snapshot_id,
                "opening_run_id": opening_run_id,
                "result_rows": len(rows),
            },
        )
        con.execute("COMMIT")
    except Exception:
        con.execute("ROLLBACK")
        raise
    if broken:
        raise ReconciliationError(f"run {run_id} blocked: {message}")
    return run_id


def run_sensitivities(run_id: str, rows: list[ResultRow], params: ParameterSet) -> pd.DataFrame:
    shock = Decimal(str(params.get("sensitivity_shock")))
    scenario_rows = [
        ScenarioRow(
            r.exposure_class, r.scenario, Decimal(str(r.pd)), Decimal(str(r.lgd)), r.ecl_cents
        )
        for r in rows
        if r.scenario != "weighted"
    ]
    return pd.DataFrame(
        [
            {
                "run_id": run_id,
                "exposure_class": x.exposure_class,
                "driver": x.driver,
                "shock": float(x.shock),
                "ecl_cents": x.ecl_cents,
            }
            for x in sensitivities(scenario_rows, params.scenario_weights(), shock)
        ]
    )


def run_summary(con: Connection, run_id: str, us_gaap: bool = False) -> pd.DataFrame:
    """Per class: basis (IFRS 9 or US GAAP allowance, or economic), exposures, EAD, model
    ECL, overlays (reported separately, the same on both bases) and the total. With
    `us_gaap`, allowance classes come from run_results_us_gaap; merchant liability stays
    economic."""
    source = (
        "(SELECT * FROM run_results_us_gaap WHERE run_id = ? UNION ALL "
        f"SELECT * FROM run_results WHERE run_id = ? AND exposure_class = '{LIABILITY}')"
        if us_gaap
        else "(SELECT * FROM run_results WHERE run_id = ?)"
    )
    label = "US GAAP" if us_gaap else "IFRS 9"
    ids = [run_id, run_id] if us_gaap else [run_id]
    return con.execute(
        "WITH m AS (SELECT exposure_class, count(*) AS exposures, sum(ead_cents) AS ead, "
        f"  sum(ecl_cents) AS ecl FROM {source} WHERE scenario = 'weighted' "
        "  GROUP BY 1), "
        "o AS (SELECT exposure_class, sum(amount_cents) AS overlay FROM run_overlays "
        "  WHERE run_id = ? GROUP BY 1) "
        f"SELECT CASE WHEN m.exposure_class = ? THEN 'economic' ELSE '{label}' END AS basis, "
        "m.exposure_class, m.exposures, m.ead / 100 AS ead_eur, m.ecl / 100 AS ecl_eur, "
        "coalesce(o.overlay, 0) / 100 AS overlay_eur, "
        "(m.ecl + coalesce(o.overlay, 0)) / 100 AS total_eur, "
        "m.ecl / nullif(m.ead, 0) AS coverage "
        "FROM m LEFT JOIN o USING (exposure_class) ORDER BY 1 DESC, 2",
        [*ids, run_id, LIABILITY],
    ).df()


def reweighted_summary(con: Connection, run_id: str, weights: dict[str, Any]) -> pd.DataFrame:
    """Model ECL by class under different scenario weights, from the run's stored
    per-scenario results (a preview: nothing is saved)."""
    w = {k: Decimal(str(v)) for k, v in weights.items()}
    if set(w) != {"base", "upside", "downside", "severe"} or sum(w.values()) != 1:
        raise ValueError("weights for base, upside, downside and severe must sum to 1")
    by_scenario = con.execute(
        "SELECT exposure_class, scenario, sum(ecl_cents) FROM run_results "
        "WHERE run_id = ? AND scenario <> 'weighted' GROUP BY 1, 2",
        [run_id],
    ).fetchall()
    totals: dict[str, Decimal] = {}
    for cls, scenario, ecl in by_scenario:
        totals[cls] = totals.get(cls, Decimal(0)) + w[scenario] * Decimal(int(ecl))
    current = run_summary(con, run_id).set_index("exposure_class")["ecl_eur"]
    return pd.DataFrame(
        [
            {
                "exposure_class": cls,
                "ecl_eur": float(current[cls]),
                "reweighted_ecl_eur": float(total / 100),
                "change_eur": float(total / 100) - float(current[cls]),
            }
            for cls, total in sorted(totals.items())
        ]
    )


def scenario_summary(con: Connection, run_id: str) -> pd.DataFrame:
    return con.execute(
        "PIVOT (SELECT exposure_class, scenario, sum(ecl_cents) / 1e8 AS ecl_m FROM run_results "
        "WHERE run_id = ? GROUP BY 1, 2) ON scenario IN "
        "('upside', 'base', 'downside', 'severe', 'weighted') USING sum(ecl_m) ORDER BY 1",
        [run_id],
    ).df()


def liability_summary(con: Connection, run_id: str) -> pd.DataFrame:
    return con.execute(
        "SELECT count(*) AS merchants, sum(gead_cents) / 1e8 AS gead_m, "
        "sum(payables_cents + deposit_cents + guarantees_lc_cents + withheld_cents) / 1e8 "
        "AS cushions_m, sum(nead_cents) / 1e8 AS nead_m, sum(nead_severe_cents) / 1e8 AS "
        "nead_severe_m, sum(el_cents) / 1e8 AS el_m, sum(ias37_provision_cents) / 1e8 AS "
        "ias37_provision_m, sum(deposit_shortfall_cents) / 1e8 AS deposit_shortfall_m, "
        "count(*) FILTER (WHERE individually_assessed) AS single_name_layer "
        "FROM merchant_liability_results WHERE run_id = ?",
        [run_id],
    ).df()


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--db", default=str(DEFAULT_DB))
    ap.add_argument("--version", default="v1")
    args = ap.parse_args(argv)
    con = connect(args.db)
    run_id = execute_run(con, args.version)
    print(f"Run {run_id}")
    with pd.option_context("display.float_format", "{:,.4f}".format, "display.width", 120):
        print(run_summary(con, run_id).to_string(index=False))
        print("\nECL by scenario (EUR m)")
        print(scenario_summary(con, run_id).to_string(index=False))
        print("\nMerchant liability (EUR m; economic view, IAS 37 provision shown separately)")
        print(liability_summary(con, run_id).to_string(index=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
