"""Financial institution exposures: cash at central and commercial banks (class 6) and
settlement receivables from schemes and partners (class 4, financial-institution side).

PD from the external rating (published default studies) over the horizon:
12 months for cash, days to settlement for settlement receivables.
LGD: senior unsecured (base / downturn); central banks 0.
Low-credit-risk exemption: ratings at or above the floor stay in stage 1.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from engine.ecl import EclResult, single_period
from engine.lgd import fi_lgd_key, scenario_lgd
from engine.params import ParameterSet
from engine.pd import period_hazard

CASH = "cash_at_banks"
SETTLEMENT = "settlement_receivables_fi"


@dataclass(frozen=True)
class FiExposure:
    exposure_id: int  # fi_id for cash, receivable_id for settlement
    fi_id: int
    kind: str  # cash | settlement
    fi_type: str  # central_bank | commercial_bank | scheme | bnpl | settlement_partner
    rating: str
    amount_cents: int
    days_to_maturity: int  # settlement receivables only


@dataclass(frozen=True)
class FiEcl:
    exposure: FiExposure
    exposure_class: str
    low_credit_risk: bool
    stage: int
    horizon_days: int
    result: EclResult


def low_credit_risk(params: ParameterSet, rating: str) -> bool:
    """At or above the floor rating; compared via PD, so no rating order is needed."""
    return params.rating_pd(rating) <= params.rating_pd(params.get("low_credit_risk_floor_rating"))


def counterparty_ecl(exposures: Sequence[FiExposure], params: ParameterSet) -> list[FiEcl]:
    weights = params.scenario_weights()
    basis = params.day_count()
    out = []
    for e in exposures:
        horizon = basis if e.kind == "cash" else max(1, e.days_to_maturity)
        pd = period_hazard(params.rating_pd(e.rating), horizon, basis)
        lgds = {s: scenario_lgd(params, fi_lgd_key(e.fi_type), s) for s in weights}
        lcr = low_credit_risk(params, e.rating)
        out.append(
            FiEcl(
                exposure=e,
                exposure_class=CASH if e.kind == "cash" else SETTLEMENT,
                low_credit_risk=lcr,
                stage=1 if lcr else 2,
                horizon_days=horizon,
                result=single_period(e.amount_cents, dict.fromkeys(weights, pd), lgds, weights),
            )
        )
    return out
