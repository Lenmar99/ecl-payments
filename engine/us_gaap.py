"""US GAAP basis: CECL (ASC 326) allowance and the ASC 450 accrual (docs/ecl-concept.md,
US GAAP basis).

Same inputs as IFRS 9; only the accounting rules differ:

- no stages: lifetime ECL for every asset; credit-impaired assets as in IFRS 9 stage 3
  (stored with stage 3, all others with no stage)
- reasonable and supportable forecast, then straight-line reversion to the long-run PD
  (engine/pd.py, reverted_annual_pd)
- no low-credit-risk exemption: central banks carry a zero-loss expectation, commercial-bank
  cash runs over its contractual life
- unconditionally cancellable commitments (undrawn Capital offers) carry no allowance
- merchant liability: ASC 450 accrual only when a loss is probable (likely to occur), at
  the low end of the range (lowest scenario) when no estimate in it is better

Classes whose IFRS 9 measure is already lifetime (trade receivables, settlement receivables,
negative merchant balances) are carried over unchanged by the runner (`carry_over`).
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Any

from engine.capital import (
    Advance,
    CapitalEcl,
    RepaymentHistory,
    assign_stage,
    behavioural_pd,
    ecl_at_stage,
    repayment_signals,
)
from engine.commitments import CapitalOffer
from engine.counterparty import CASH, SETTLEMENT, FiExposure
from engine.ecl import EclResult, ResultRow, round_cents, single_period
from engine.issuing import IssuingEcl, NegativeBalance, issuing_stage
from engine.lgd import fi_lgd_key, scenario_lgd
from engine.merchant_liability import LGD_KEY as LIABILITY_LGD
from engine.merchant_liability import MerchantLiability
from engine.params import ParameterSet
from engine.pd import period_hazard
from engine.scenarios import PdShifter, scenario_pds

# classes whose IFRS 9 result is already lifetime: copied, with stage kept only if impaired
CARRY_OVER = ("trade_receivables", SETTLEMENT, "negative_balances_merchant")


def settings(params: ParameterSet) -> Mapping[str, Any]:
    return params.get("us_gaap")  # type: ignore[no-any-return]


def carry_over(row: ResultRow) -> ResultRow:
    """An IFRS 9 lifetime row as a US GAAP row: no stages, impaired kept as 3."""
    return ResultRow(
        row.exposure_class,
        row.exposure_id,
        row.scenario,
        3 if row.stage == 3 else None,
        row.pd,
        row.lgd,
        row.ead_cents,
        row.ecl_cents,
    )


def capital_us_gaap(
    advances: Sequence[tuple[Advance, RepaymentHistory]],
    reporting_date: date,
    params: ParameterSet,
    shifter: PdShifter | None = None,
) -> list[CapitalEcl]:
    """Lifetime ECL with reversion for every advance; impaired advances as stage 3.
    `stage` is 3 for impaired advances and 1 otherwise (the runner stores no stage)."""
    out = []
    for adv, hist in advances:
        s = repayment_signals(adv, hist, reporting_date, params)
        pd = behavioural_pd(adv, s, params)
        ifrs_stage, triggers = assign_stage(adv, s, pd, params)
        stage = 3 if ifrs_stage == 3 else 1
        res, life, horizon = ecl_at_stage(adv, s, pd, stage, params, shifter, us_gaap=True)
        out.append(
            CapitalEcl(adv, s, pd, stage, triggers if stage == 3 else (), life, horizon, res)
        )
    return out


def issuing_us_gaap(
    rows: Sequence[NegativeBalance], params: ParameterSet, shifter: PdShifter | None = None
) -> list[IssuingEcl]:
    """Lifetime (expected life of the balance) for every balance; impaired as stage 3.
    The expected life is shorter than the forecast period, so no reversion applies."""
    weights = params.scenario_weights()
    basis = params.day_count()
    life = int(params.get("issuing_negative_balance_horizon_days"))
    if life > int(settings(params)["forecast_period_days"]):
        raise ValueError("Issuing expected life exceeds the US GAAP forecast period")
    out = []
    for b in rows:
        impaired = issuing_stage(b, params) == 3
        if impaired:
            hazards = dict.fromkeys(weights, Decimal(1))
        else:
            annual = scenario_pds(
                shifter, params, params.grade_pd(b.internal_rating), b.region, b.category
            )
            hazards = {s: period_hazard(annual[s], life, basis) for s in weights}
        lgds = {s: scenario_lgd(params, "issuing_negative_balance", s) for s in weights}
        res = single_period(b.amount_cents, hazards, lgds, weights)
        out.append(IssuingEcl(b, 3 if impaired else 1, 0 if impaired else life, res))
    return out


@dataclass(frozen=True)
class CashEcl:
    exposure: FiExposure
    zero_loss: bool
    horizon_days: int
    result: EclResult


def cash_us_gaap(exposures: Sequence[FiExposure], params: ParameterSet) -> list[CashEcl]:
    """Cash at banks: zero-loss expectation for listed counterparty types (central banks),
    otherwise rating PD over the contractual life. Settlement receivables are carried over."""
    weights = params.scenario_weights()
    basis = params.day_count()
    g = settings(params)
    zero_types = set(g["zero_loss_fi_types"])
    life = int(g["cash_contractual_life_days"])
    out = []
    for e in exposures:
        if e.kind != "cash":
            continue
        zero = e.fi_type in zero_types
        pd = Decimal(0) if zero else period_hazard(params.rating_pd(e.rating), life, basis)
        lgds = {s: scenario_lgd(params, fi_lgd_key(e.fi_type), s) for s in weights}
        res = single_period(e.amount_cents, dict.fromkeys(weights, pd), lgds, weights)
        out.append(CashEcl(e, zero, 0 if zero else life, res))
    return out


@dataclass(frozen=True)
class OfferEcl:
    offer: CapitalOffer
    cancellable: bool
    ead_cents: int
    result: EclResult


def offers_us_gaap(
    rows: Sequence[CapitalOffer],
    ifrs_ead_cents: Sequence[int],
    ifrs_results: Sequence[EclResult],
    params: ParameterSet,
) -> list[OfferEcl]:
    """Unconditionally cancellable offers carry no allowance (EAD and ECL 0); otherwise the
    IFRS 9 measure is kept (12-month = the offer's life until it lapses)."""
    weights = params.scenario_weights()
    cancellable = (
        "undrawn_capital_offer" in settings(params)["unconditionally_cancellable_commitments"]
    )
    out = []
    for o, ead, res in zip(rows, ifrs_ead_cents, ifrs_results, strict=True):
        if cancellable:
            zero = dict.fromkeys(weights, Decimal(0))
            out.append(OfferEcl(o, True, 0, single_period(0, zero, zero, weights)))
        else:
            out.append(OfferEcl(o, False, ead, res))
    return out


def asc450_accrual_cents(m: MerchantLiability, params: ParameterSet) -> int:
    """ASC 450: accrue when a loss is probable (likely to occur); with no better estimate in
    the range, the low end: min over scenarios of LGD_s x NEAD_s."""
    g = settings(params)
    if m.exposure.credit_event not in g["asc450_probable_events"]:
        return 0
    weights = params.scenario_weights()
    amounts = [scenario_lgd(params, LIABILITY_LGD, s) * m.waterfalls[s].nead_cents for s in weights]
    return round_cents(min(amounts))


__all__ = [
    "CARRY_OVER",
    "CASH",
    "CashEcl",
    "OfferEcl",
    "asc450_accrual_cents",
    "capital_us_gaap",
    "carry_over",
    "cash_us_gaap",
    "issuing_us_gaap",
    "offers_us_gaap",
]
