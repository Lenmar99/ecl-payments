"""Negative merchant balances on acquiring (class 4, merchant side).

Rides on the merchant PD used in the merchant liability module (internal grade), over a
lifetime horizon. Credit-impaired (PD = 100%) past the credit-impaired DPD or when the
merchant is offboarded, insolvent or under fraud investigation. LGD: unsecured merchant
claim after netting (settlement_merchant).
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from decimal import Decimal

from engine.ecl import EclResult, single_period
from engine.issuing import NegativeBalance
from engine.lgd import scenario_lgd
from engine.params import ParameterSet
from engine.pd import period_hazard
from engine.scenarios import PdShifter, scenario_pds

EXPOSURE_CLASS = "negative_balances_merchant"
LGD_KEY = "settlement_merchant"


@dataclass(frozen=True)
class NegativeBalanceEcl:
    balance: NegativeBalance
    credit_impaired: bool
    write_off_due: bool
    result: EclResult

    @property
    def stage(self) -> int | None:
        return 3 if self.credit_impaired else None


def negative_balance_ecl(
    rows: Sequence[NegativeBalance], params: ParameterSet, shifter: PdShifter | None = None
) -> list[NegativeBalanceEcl]:
    weights = params.scenario_weights()
    basis = params.day_count()
    horizon = int(params.get("merchant_negative_balance_horizon_days"))
    impaired_dpd = int(params.get("credit_impaired_dpd"))
    events = params.get("staging_thresholds")["stage3_credit_events"]
    write_off_dpd = int(params.get("write_off_policy")["max_days_past_due"])
    lgds = {s: scenario_lgd(params, LGD_KEY, s) for s in weights}
    out = []
    for b in rows:
        impaired = (
            b.days_past_due > impaired_dpd
            or b.account_status == "offboarded"
            or b.credit_event in events
        )
        if impaired:
            hazards = dict.fromkeys(weights, Decimal(1))
        else:
            annual = scenario_pds(
                shifter, params, params.grade_pd(b.internal_rating), b.region, b.category
            )
            hazards = {s: period_hazard(annual[s], horizon, basis) for s in weights}
        out.append(
            NegativeBalanceEcl(
                balance=b,
                credit_impaired=impaired,
                write_off_due=b.days_past_due > write_off_dpd,
                result=single_period(b.amount_cents, hazards, lgds, weights),
            )
        )
    return out
