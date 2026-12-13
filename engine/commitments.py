"""Off-balance commitments (class 7): undrawn Capital offers.

EAD = notional x credit conversion factor. 12-month ECL with the merchant's grade PD
and Capital LGD; stage 2 if the merchant is on the watchlist. Offers to merchants that
are offboarded, insolvent or under fraud investigation are withdrawn (EAD 0).
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from decimal import ROUND_HALF_EVEN, Decimal

from engine.ecl import EclResult, single_period
from engine.lgd import scenario_lgd
from engine.params import ParameterSet, dec
from engine.scenarios import PdShifter, scenario_pds

EXPOSURE_CLASS = "undrawn_capital_offers"
LGD_KEY = "capital"


@dataclass(frozen=True)
class CapitalOffer:
    commitment_id: int
    merchant_id: int
    notional_cents: int
    ccf: Decimal
    internal_rating: int
    watchlist: bool
    account_status: str
    credit_event: str | None
    region: str = ""
    category: str = ""


@dataclass(frozen=True)
class CommitmentEcl:
    offer: CapitalOffer
    ead_cents: int
    stage: int
    withdrawn: bool
    result: EclResult


def commitment_ecl(
    rows: Sequence[CapitalOffer], params: ParameterSet, shifter: PdShifter | None = None
) -> list[CommitmentEcl]:
    weights = params.scenario_weights()
    events = params.get("staging_thresholds")["stage3_credit_events"]
    out = []
    for o in rows:
        withdrawn = o.account_status == "offboarded" or o.credit_event in events
        ead = (
            0
            if withdrawn
            else int((Decimal(o.notional_cents) * dec(o.ccf)).quantize(Decimal(1), ROUND_HALF_EVEN))
        )
        hazards = scenario_pds(  # 12-month PD per scenario
            shifter, params, params.grade_pd(o.internal_rating), o.region, o.category
        )
        lgds = {s: scenario_lgd(params, LGD_KEY, s) for s in weights}
        out.append(
            CommitmentEcl(
                offer=o,
                ead_cents=ead,
                stage=2 if o.watchlist else 1,
                withdrawn=withdrawn,
                result=single_period(ead, hazards, lgds, weights),
            )
        )
    return out
