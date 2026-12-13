"""Capital: merchant cash advances, IFRS 9 general approach (docs/ecl-concept.md).

Cash advances have no schedule, so days past due is replaced by repayment signals
read from the daily holdback history:

- pace ratio: holdback collected in the last N days / pace implied at origination
- days without payment
- sales ratio: average daily sales in the recent window / the prior window

PD: behavioural, logit(PD) = logit(grade PD) + sum(beta x signal).
Stage 3: no repayment for 90 days, offboarded, insolvent or fraud investigation.
Stage 2: pace below 50% of expected, no repayment for 30 days, sales down 40%,
PD doubled since origination and above the floor, or watchlist.
ECL horizon: 12 months (stage 1), remaining life (stage 2), PD = 100% (stage 3).
US GAAP (engine/us_gaap.py): remaining life for every advance, with the annual PD reverting
from the scenario PD to the long-run PD after the forecast period; impaired as stage 3.
Remaining life = outstanding / recent repayment pace, capped. EAD runs off with that
pace; losses are discounted at the effective rate implied by the fee.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import date
from decimal import ROUND_CEILING, ROUND_HALF_EVEN, Decimal, localcontext

from engine.ecl import PRECISION, EclInput, EclResult, ScenarioPath, expected_credit_loss
from engine.lgd import scenario_lgd
from engine.params import ParameterSet, dec
from engine.pd import period_hazard, reverted_annual_pd
from engine.scenarios import PdShifter, scenario_pds

EXPOSURE_CLASS = "capital"
LGD_KEY = "capital"
ZERO, ONE = Decimal(0), Decimal(1)


@dataclass(frozen=True)
class Advance:
    advance_id: int
    merchant_id: int
    amount_cents: int
    fee_cents: int
    origination_date: date
    expected_daily_pace_cents: int
    expected_term_days: int
    internal_rating: int  # current
    origination_rating: int
    watchlist: bool
    account_status: str
    credit_event: str | None
    region: str = ""
    category: str = ""


@dataclass(frozen=True)
class RepaymentHistory:
    """Daily holdback collections and sales since origination (one entry per day)."""

    dates: Sequence[date]
    collected_cents: Sequence[int]
    sales_cents: Sequence[int]


@dataclass(frozen=True)
class Signals:
    outstanding_cents: int
    age_days: int
    pace_ratio: Decimal | None  # None while younger than the pace window
    days_without_payment: int
    sales_ratio: Decimal | None  # None without enough prior history
    forward_pace_cents: Decimal  # expected daily collection from here on


@dataclass(frozen=True)
class CapitalEcl:
    advance: Advance
    signals: Signals
    pd_12m: Decimal
    stage: int
    triggers: tuple[str, ...]
    life_days: int
    horizon_days: int
    result: EclResult
    interest_on_net_carrying_amount: bool = field(default=False)


def _logit(p: Decimal) -> Decimal:
    return (p / (ONE - p)).ln()


def _inv_logit(x: Decimal) -> Decimal:
    return ONE / (ONE + (-x).exp())


def repayment_signals(
    adv: Advance, hist: RepaymentHistory, reporting_date: date, params: ParameterSet
) -> Signals:
    th = params.get("staging_thresholds")
    pace_days = int(th["pace_deficit_days"])
    recent_days = int(th["sales_recent_days"])
    prior_days = int(th["sales_drop_lookback_days"])
    min_hist = int(th["min_history_days"])

    age = (reporting_date - adv.origination_date).days
    collected_total = 0
    collected_window = 0
    last_paid: date | None = None
    recent: list[int] = []
    prior: list[int] = []
    for d, c, s in zip(hist.dates, hist.collected_cents, hist.sales_cents, strict=True):
        k = (reporting_date - d).days  # 0 = reporting date
        if k < 0:
            continue
        collected_total += c
        if c > 0 and (last_paid is None or d > last_paid):
            last_paid = d
        if k < pace_days:
            collected_window += c
        if k < recent_days:
            recent.append(s)
        elif k < recent_days + prior_days:
            prior.append(s)

    expected_window = adv.expected_daily_pace_cents * pace_days
    if age >= pace_days and expected_window > 0:
        pace_ratio: Decimal | None = Decimal(collected_window) / Decimal(expected_window)
        forward = Decimal(collected_window) / Decimal(pace_days)
    else:
        pace_ratio = None
        forward = Decimal(adv.expected_daily_pace_cents)
    sales_ratio: Decimal | None = None
    if len(prior) >= min_hist and recent and sum(prior) > 0:
        sales_ratio = (Decimal(sum(recent)) / len(recent)) / (Decimal(sum(prior)) / len(prior))
    return Signals(
        outstanding_cents=adv.amount_cents + adv.fee_cents - collected_total,
        age_days=age,
        pace_ratio=pace_ratio,
        days_without_payment=(reporting_date - last_paid).days if last_paid else age,
        sales_ratio=sales_ratio,
        forward_pace_cents=forward,
    )


def behavioural_pd(adv: Advance, s: Signals, params: ParameterSet) -> Decimal:
    """12-month PD: grade PD shifted on the logit scale by the repayment signals."""
    b = {k: dec(v) for k, v in params.get("capital_behavioural_betas").items()}
    cap_days = int(params.get("staging_thresholds")["no_repayment_stage3_days"])
    with localcontext() as ctx:
        ctx.prec = PRECISION
        x = _logit(params.grade_pd(adv.internal_rating))
        if s.pace_ratio is not None:
            x += b["pace_shortfall"] * max(ZERO, ONE - s.pace_ratio)
        x += b["days_without_payment_per_30"] * Decimal(min(s.days_without_payment, cap_days)) / 30
        if s.sales_ratio is not None:
            x += b["sales_decline"] * max(ZERO, ONE - s.sales_ratio)
        return _inv_logit(x)


def assign_stage(
    adv: Advance, s: Signals, pd_now: Decimal, params: ParameterSet
) -> tuple[int, tuple[str, ...]]:
    th = params.get("staging_thresholds")
    stage3 = []
    if s.days_without_payment >= int(th["no_repayment_stage3_days"]):
        stage3.append("no_repayment_90d")
    if adv.account_status == "offboarded":
        stage3.append("offboarded")
    if adv.credit_event in th["stage3_credit_events"]:
        stage3.append(str(adv.credit_event))
    if stage3:
        return 3, tuple(stage3)
    stage2 = []
    if s.pace_ratio is not None and s.pace_ratio < dec(th["pace_deficit_ratio"]):
        stage2.append("pace_deficit")
    if s.days_without_payment >= int(th["no_repayment_stage2_days"]):
        stage2.append("no_repayment_30d")
    if s.sales_ratio is not None and s.sales_ratio <= ONE - dec(th["sales_drop_ratio"]):
        stage2.append("sales_drop")
    pd_orig = params.grade_pd(adv.origination_rating)
    if pd_now >= dec(th["pd_multiple_since_origination"]) * pd_orig and pd_now >= dec(
        th["pd_absolute_floor"]
    ):
        stage2.append("pd_doubled")
    if adv.watchlist:
        stage2.append("watchlist")
    return (2, tuple(stage2)) if stage2 else (1, ())


def remaining_life_days(s: Signals, params: ParameterSet) -> int:
    max_life = int(params.get("capital_term_structure")["max_life_days"])
    if s.forward_pace_cents <= 0:
        return max_life
    life = (Decimal(s.outstanding_cents) / s.forward_pace_cents).to_integral_value(ROUND_CEILING)
    return min(int(life), max_life)


def ecl_at_stage(
    adv: Advance,
    s: Signals,
    pd_12m: Decimal,
    stage: int,
    params: ParameterSet,
    shifter: PdShifter | None = None,
    us_gaap: bool = False,
) -> tuple[EclResult, int, int]:
    """ECL for a given stage. Returns (result, remaining life days, horizon days).
    With `us_gaap`, stages 1 and 2 both run over the remaining life and each period's
    annual PD reverts to the long-run PD (`pd_12m` without the macro shift)."""
    weights = params.scenario_weights()
    lgds = {sc: scenario_lgd(params, LGD_KEY, sc) for sc in weights}
    outstanding = max(0, s.outstanding_cents)
    life = remaining_life_days(s, params)
    if stage == 3:
        res = expected_credit_loss(
            EclInput(
                ead_cents=[outstanding],
                scenarios={sc: ScenarioPath([ONE], [lgds[sc]]) for sc in weights},
                weights=weights,
            )
        )
        return res, life, 0
    basis = params.day_count()
    horizon = min(life, basis) if stage == 1 and not us_gaap else life
    period = int(params.get("capital_term_structure")["period_days"])
    days = [period] * (horizon // period) + ([horizon % period] if horizon % period else [])
    ead: list[int] = []
    elapsed = 0
    for d in days:
        runoff = s.forward_pace_cents * elapsed
        ead.append(max(0, int((outstanding - runoff).quantize(ONE, rounding=ROUND_HALF_EVEN))))
        elapsed += d
    with localcontext() as ctx:
        ctx.prec = PRECISION
        annual = scenario_pds(shifter, params, pd_12m, adv.region, adv.category)
        if us_gaap:
            g = params.get("us_gaap")
            fc, rv = int(g["forecast_period_days"]), int(g["reversion_period_days"])
            starts = [sum(days[:i]) for i in range(len(days))]
            hazards = {
                sc: [
                    period_hazard(reverted_annual_pd(annual[sc], pd_12m, e, fc, rv), d, basis)
                    for e, d in zip(starts, days, strict=True)
                ]
                for sc in weights
            }
        else:
            hazards = {sc: [period_hazard(annual[sc], d, basis) for d in days] for sc in weights}
        daily_growth = (Decimal(adv.amount_cents + adv.fee_cents) / adv.amount_cents) ** (
            ONE / adv.expected_term_days
        )
        factors, cum = [], 0
        for d in days:
            cum += d
            factors.append(daily_growth ** (-cum))
    res = expected_credit_loss(
        EclInput(
            ead_cents=ead,
            scenarios={sc: ScenarioPath(hazards[sc], [lgds[sc]] * len(days)) for sc in weights},
            weights=weights,
            discount_factors=factors,
        )
    )
    return res, life, horizon


def capital_ecl(
    advances: Sequence[tuple[Advance, RepaymentHistory]],
    reporting_date: date,
    params: ParameterSet,
    shifter: PdShifter | None = None,
) -> list[CapitalEcl]:
    """Staging uses the point-in-time behavioural PD; scenario PDs drive the ECL sum."""
    out = []
    for adv, hist in advances:
        s = repayment_signals(adv, hist, reporting_date, params)
        pd = behavioural_pd(adv, s, params)
        stage, triggers = assign_stage(adv, s, pd, params)
        res, life, horizon = ecl_at_stage(adv, s, pd, stage, params, shifter)
        out.append(
            CapitalEcl(
                adv,
                s,
                pd,
                stage,
                triggers,
                life,
                horizon,
                res,
                interest_on_net_carrying_amount=stage == 3,
            )
        )
    return out
