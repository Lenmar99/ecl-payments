"""Trade receivables: IFRS 9 simplified approach (lifetime ECL).

Collective: provision matrix, loss rate = base rate(aging bucket) x segment
multiplier x forward-looking factor(scenario), capped at 100%. Buckets whose
base rate is already 100% stay at 100% in every scenario.

Individual: counterparties above the single-name threshold, on the watchlist or
with an inactive account. PD from the internal rating over the collection
horizon (100% if credit-impaired), LGD base or downturn by scenario.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass
from decimal import Decimal

from engine.ecl import EclResult, single_period
from engine.lgd import TRADE, scenario_lgd
from engine.params import ParameterSet, dec
from engine.pd import period_hazard
from engine.scenarios import PdShifter, scenario_pds

EXPOSURE_CLASS = "trade_receivables"
ONE = Decimal(1)


@dataclass(frozen=True)
class Receivable:
    receivable_id: int
    counterparty_id: int
    amount_cents: int
    days_past_due: int
    aging_bucket: str
    segment: str  # merchant size tier
    internal_rating: int
    account_status: str  # active | dormant | offboarded
    watchlist: bool
    region: str = ""  # for the macro satellite shift (individual assessment)
    category: str = ""


@dataclass(frozen=True)
class ReceivableEcl:
    receivable: Receivable
    method: str  # collective | individual
    credit_impaired: bool
    write_off_due: bool
    result: EclResult

    @property
    def stage(self) -> int | None:
        """Simplified approach has no staging; credit-impaired balances are reported as stage 3."""
        return 3 if self.credit_impaired else None


def aging_bucket(days_past_due: int, params: ParameterSet) -> str:
    """Bucket from the provision matrix's own labels: 'current' (not past due), 'a-b'
    (a to b days inclusive) and 'n+' (more than n days, matching the write-off limit)."""
    labels: list[str] = [str(k) for k in params.get("provision_matrix_base_rates")]
    for label in labels:
        if label == "current":
            if days_past_due <= 0:
                return label
        elif label.endswith("+"):
            if days_past_due > int(label[:-1]):
                return label
        else:
            lo, hi = (int(x) for x in label.split("-"))
            if lo <= days_past_due <= hi:
                return label
    raise ValueError(f"no aging bucket for {days_past_due} days past due")


def provision_rate(params: ParameterSet, bucket: str, segment: str, scenario: str) -> Decimal:
    base = dec(params.get("provision_matrix_base_rates")[bucket])
    if base >= ONE:
        return ONE
    seg = dec(params.get("provision_matrix_segment_multipliers")[segment])
    fl = dec(params.get("provision_matrix_forward_looking")[scenario])
    return min(ONE, base * seg * fl)


def individually_assessed(rows: Sequence[Receivable], params: ParameterSet) -> set[int]:
    threshold = params.individual_threshold_cents("trade_receivable_threshold_eur")
    totals: dict[int, int] = defaultdict(int)
    for r in rows:
        totals[r.counterparty_id] += r.amount_cents
    return {
        r.counterparty_id
        for r in rows
        if totals[r.counterparty_id] >= threshold or r.watchlist or r.account_status != "active"
    }


def credit_impaired(rows: Sequence[Receivable], params: ParameterSet) -> set[int]:
    """Counterparties in default: any balance past the credit-impaired DPD, or offboarded."""
    dpd = int(params.get("credit_impaired_dpd"))
    return {
        r.counterparty_id for r in rows if r.days_past_due > dpd or r.account_status == "offboarded"
    }


def trade_receivables_ecl(
    rows: Sequence[Receivable], params: ParameterSet, shifter: PdShifter | None = None
) -> list[ReceivableEcl]:
    weights = params.scenario_weights()
    individual = individually_assessed(rows, params)
    impaired = credit_impaired(rows, params)
    horizon = int(params.get("trade_receivable_horizon_days"))
    write_off_dpd = int(params.get("write_off_policy")["max_days_past_due"])
    basis = params.day_count()
    out = []
    for r in rows:
        if r.counterparty_id in individual:
            method = "individual"
            is_impaired = r.counterparty_id in impaired
            if is_impaired:
                hazards = dict.fromkeys(weights, ONE)
            else:
                annual = scenario_pds(
                    shifter, params, params.grade_pd(r.internal_rating), r.region, r.category
                )
                hazards = {s: period_hazard(annual[s], horizon, basis) for s in weights}
            lgds = {s: scenario_lgd(params, TRADE, s) for s in weights}
        else:
            method = "collective"
            is_impaired = r.days_past_due > int(params.get("credit_impaired_dpd"))
            # matrix rates are loss rates (PD x LGD already combined): LGD = 1
            hazards = {s: provision_rate(params, r.aging_bucket, r.segment, s) for s in weights}
            lgds = dict.fromkeys(weights, ONE)
        out.append(
            ReceivableEcl(
                receivable=r,
                method=method,
                credit_impaired=is_impaired,
                write_off_due=r.days_past_due > write_off_dpd,
                result=single_period(r.amount_cents, hazards, lgds, weights),
            )
        )
    return out
