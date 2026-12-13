"""Issuing and Accounts: drawn negative card balances (class 5), IFRS 9 general approach.

Staging on days in arrears: stage 2 from 30 days (or watchlist), stage 3 from 90
days or when the merchant is offboarded, insolvent or under fraud investigation.
PD from the merchant's internal grade; horizon 12 months capped at the balance's
expected life (stage 1) or the expected life (stage 2); stage 3 PD = 100%.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from decimal import Decimal

from engine.ecl import EclResult, single_period
from engine.lgd import scenario_lgd
from engine.params import ParameterSet
from engine.pd import period_hazard
from engine.scenarios import PdShifter, scenario_pds

EXPOSURE_CLASS = "issuing_negative_balances"
LGD_KEY = "issuing_negative_balance"


@dataclass(frozen=True)
class NegativeBalance:
    receivable_id: int
    merchant_id: int
    amount_cents: int
    days_past_due: int
    internal_rating: int
    watchlist: bool
    account_status: str
    credit_event: str | None
    region: str = ""
    category: str = ""


@dataclass(frozen=True)
class IssuingEcl:
    balance: NegativeBalance
    stage: int
    horizon_days: int
    result: EclResult


def issuing_stage(b: NegativeBalance, params: ParameterSet) -> int:
    th = params.get("staging_thresholds")
    if (
        b.days_past_due >= int(th["issuing_dpd_stage3"])
        or b.account_status == "offboarded"
        or b.credit_event in th["stage3_credit_events"]
    ):
        return 3
    if b.days_past_due >= int(th["issuing_dpd_stage2"]) or b.watchlist:
        return 2
    return 1


def issuing_ecl(
    rows: Sequence[NegativeBalance], params: ParameterSet, shifter: PdShifter | None = None
) -> list[IssuingEcl]:
    weights = params.scenario_weights()
    basis = params.day_count()
    life = int(params.get("issuing_negative_balance_horizon_days"))
    out = []
    for b in rows:
        stage = issuing_stage(b, params)
        horizon = 0 if stage == 3 else (min(basis, life) if stage == 1 else life)
        if stage == 3:
            hazards = dict.fromkeys(weights, Decimal(1))
        else:
            annual = scenario_pds(
                shifter, params, params.grade_pd(b.internal_rating), b.region, b.category
            )
            hazards = {s: period_hazard(annual[s], horizon, basis) for s in weights}
        lgds = {s: scenario_lgd(params, LGD_KEY, s) for s in weights}
        res = single_period(b.amount_cents, hazards, lgds, weights)
        out.append(IssuingEcl(b, stage, horizon, res))
    return out
