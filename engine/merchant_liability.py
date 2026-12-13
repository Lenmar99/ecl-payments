"""Merchant potential liability (class 1) - economic view (docs/ecl-concept.md).

What the acquirer loses if a merchant fails while shoppers can still claim money back.

GEAD per payment method m and scenario s:
    undelivered = V_daily_m x D_fulfil x phi_s x undelivered claim share(category)
    chargebacks = V_daily_m x dispute window_m x cb_m x lambda(risk tier)
    refunds     = V_daily_m x refund window x rf_m x lambda_rf
Only reversible methods carry exposure (push payments cannot be clawed back).

NEAD_s = max(0, GEAD_s - payables held - deposit - guarantees and LCs - settlements withheld)
EL     = sum_s w_s x PD(horizon) x LGD_s x NEAD_s, horizon = max(fulfilment, dispute window)

Accounting link: EL is not booked. An IAS 37 provision (best estimate LGD x NEAD,
scenario-weighted) is recognised only when an outflow is probable (merchant insolvent or
under fraud investigation). Kept separate from the IFRS 9 allowance.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass, field
from decimal import ROUND_HALF_EVEN, Decimal, localcontext

from engine.ecl import PRECISION, EclResult, ScenarioResult, round_cents
from engine.lgd import scenario_lgd
from engine.params import ParameterSet, dec
from engine.pd import period_hazard
from engine.scenarios import PdShifter, scenario_pds

EXPOSURE_CLASS = "merchant_liability_economic"
LGD_KEY = "merchant_unsecured"
ZERO, ONE = Decimal(0), Decimal(1)


def _cents(x: Decimal) -> int:
    return int(x.quantize(ONE, rounding=ROUND_HALF_EVEN))


@dataclass(frozen=True)
class MethodStats:
    payment_method: str
    avg_daily_volume_cents: int
    chargeback_rate: Decimal  # share of volume
    refund_rate: Decimal
    fulfilment_days: int


@dataclass(frozen=True)
class EarlyWarningInputs:
    volume_recent_daily: Decimal = ZERO
    volume_prior_daily: Decimal = ZERO
    chargeback_ratio_recent: Decimal = ZERO
    chargeback_ratio_prior: Decimal = ZERO
    fulfilment_recent: Decimal = ZERO
    fulfilment_prior: Decimal = ZERO
    negative_balance_days: int = 0


@dataclass(frozen=True)
class MerchantExposure:
    merchant_id: int
    merchant_category: str
    risk_tier: str
    internal_rating: int
    take_rate_bps: Decimal
    watchlist: bool
    credit_event: str | None
    methods: Sequence[MethodStats]
    avg_daily_settlement_cents: int
    payables_held_cents: int
    deposit_cents: int
    guarantees_cents: int
    letters_of_credit_cents: int
    early_warning: EarlyWarningInputs = field(default_factory=EarlyWarningInputs)
    region: str = ""


@dataclass(frozen=True)
class MethodGead:
    payment_method: str
    undelivered_cents: int
    chargebacks_cents: int
    refunds_cents: int

    @property
    def total_cents(self) -> int:
        return self.undelivered_cents + self.chargebacks_cents + self.refunds_cents


@dataclass(frozen=True)
class Waterfall:
    """Gross-to-net exposure at default for one scenario (cents)."""

    gead_cents: int
    payables_cents: int
    deposit_cents: int
    guarantees_lc_cents: int
    withheld_cents: int

    @property
    def nead_cents(self) -> int:
        cushions = self.payables_cents + self.deposit_cents + self.guarantees_lc_cents
        return max(0, self.gead_cents - cushions - self.withheld_cents)


@dataclass(frozen=True)
class MerchantLiability:
    exposure: MerchantExposure
    horizon_days: int
    pd_horizon: Decimal
    methods: dict[str, list[MethodGead]]  # by scenario
    waterfalls: dict[str, Waterfall]  # by scenario
    el: EclResult
    el_bps_of_volume: Decimal
    required_deposit_cents: int
    deposit_shortfall_cents: int
    single_name_utilization: Decimal
    probable_outflow: bool
    ias37_provision_cents: int
    flags: tuple[str, ...]
    individually_assessed: bool = False


def method_gead(
    e: MerchantExposure, m: MethodStats, scenario: str, params: ParameterSet
) -> MethodGead:
    ml = params.get("merchant_liability")
    if m.payment_method not in ml["reversible_methods"]:
        return MethodGead(m.payment_method, 0, 0, 0)
    v = Decimal(m.avg_daily_volume_cents)
    phi = dec(params.get("pre_default_volume_factor")[scenario])
    shares = params.get("undelivered_claim_share")
    share = dec(shares.get(e.merchant_category, shares["default"]))
    window = int(params.get("dispute_windows_days")[m.payment_method]["normal"])
    lam = dec(params.get("default_claim_uplift")[e.risk_tier])
    with localcontext() as ctx:
        ctx.prec = PRECISION
        return MethodGead(
            m.payment_method,
            undelivered_cents=_cents(v * m.fulfilment_days * phi * share),
            chargebacks_cents=_cents(v * window * m.chargeback_rate * lam),
            refunds_cents=_cents(
                v * int(ml["refund_window_days"]) * m.refund_rate * dec(ml["refund_default_uplift"])
            ),
        )


def exposure_horizon_days(e: MerchantExposure, params: ParameterSet) -> int:
    """max(fulfilment horizon, dispute window) over the merchant's reversible methods."""
    ml = params.get("merchant_liability")
    windows = params.get("dispute_windows_days")
    days = [
        max(m.fulfilment_days, int(windows[m.payment_method]["normal"]))
        for m in e.methods
        if m.payment_method in ml["reversible_methods"] and m.avg_daily_volume_cents > 0
    ]
    return max(days, default=0)


def early_warning_flags(e: MerchantExposure, params: ParameterSet) -> tuple[str, ...]:
    t = params.get("early_warning")
    w = e.early_warning
    flags = []
    if w.volume_prior_daily > 0 and w.volume_recent_daily >= dec(t["volume_spike_ratio"]) * (
        w.volume_prior_daily
    ):
        flags.append("volume_spike")
    if w.chargeback_ratio_prior > 0 and w.chargeback_ratio_recent >= dec(
        t["chargeback_trend_ratio"]
    ) * (w.chargeback_ratio_prior):
        flags.append("chargebacks_rising")
    if w.fulfilment_prior > 0 and w.fulfilment_recent >= dec(t["fulfilment_lengthening_ratio"]) * (
        w.fulfilment_prior
    ):
        flags.append("fulfilment_lengthening")
    if w.negative_balance_days >= int(t["negative_balance_days"]):
        flags.append("negative_balance")
    if e.watchlist:
        flags.append("watchlist")
    return tuple(flags)


def merchant_liability(
    e: MerchantExposure, params: ParameterSet, shifter: PdShifter | None = None
) -> MerchantLiability:
    weights = params.scenario_weights()
    ml = params.get("merchant_liability")
    withheld = e.avg_daily_settlement_cents * int(ml["future_settlement_withhold_days"])
    methods = {s: [method_gead(e, m, s, params) for m in e.methods] for s in weights}
    guarantees = e.guarantees_cents + e.letters_of_credit_cents
    waterfalls = {
        s: Waterfall(
            gead_cents=sum(g.total_cents for g in methods[s]),
            payables_cents=e.payables_held_cents,
            deposit_cents=e.deposit_cents,
            guarantees_lc_cents=guarantees,
            withheld_cents=max(0, withheld),
        )
        for s in weights
    }
    horizon = exposure_horizon_days(e, params)
    probable = e.credit_event in ml["probable_outflow_events"]
    if probable:
        pds = dict.fromkeys(weights, ONE)
    else:
        annual = scenario_pds(
            shifter, params, params.grade_pd(e.internal_rating), e.region, e.merchant_category
        )
        pds = {s: period_hazard(annual[s], horizon, params.day_count()) for s in weights}
    pd = pds["base"]
    lgds = {s: scenario_lgd(params, LGD_KEY, s) for s in weights}

    # NEAD differs by scenario, so the sum is built here rather than via EclInput
    with localcontext() as ctx:
        ctx.prec = PRECISION
        per_scenario = {
            s: ScenarioResult(
                pd=pds[s], lgd=lgds[s], ecl_cents=pds[s] * lgds[s] * waterfalls[s].nead_cents
            )
            for s in weights
        }
        el = EclResult(
            ecl_cents=round_cents(
                sum((weights[s] * r.ecl_cents for s, r in per_scenario.items()), ZERO)
            ),
            weighted_pd=sum((weights[s] * pds[s] for s in weights), ZERO),
            weighted_lgd=sum((weights[s] * lgds[s] for s in weights), ZERO),
            scenarios=per_scenario,
        )
        provision = (
            round_cents(
                sum((weights[s] * lgds[s] * waterfalls[s].nead_cents for s in weights), ZERO)
            )
            if probable
            else 0
        )
    base_ead = waterfalls["base"].nead_cents

    volume_window = sum(m.avg_daily_volume_cents for m in e.methods) * horizon
    el_bps = Decimal(el.ecl_cents) / Decimal(volume_window) * 10_000 if volume_window else ZERO

    appetite = params.get("deposit_appetite")
    sev = waterfalls[appetite["scenario"]]
    before_deposit = max(
        0, sev.gead_cents - sev.payables_cents - sev.guarantees_lc_cents - sev.withheld_cents
    )
    coverage = dec(appetite["coverage_by_grade"][str(e.internal_rating)])
    required = _cents(coverage * before_deposit)
    limit = Decimal(params.get("merchant_limits")["single_name_nead_eur"]) * 100
    return MerchantLiability(
        exposure=e,
        horizon_days=horizon,
        pd_horizon=pd,
        methods=methods,
        waterfalls=waterfalls,
        el=el,
        el_bps_of_volume=el_bps,
        required_deposit_cents=required,
        deposit_shortfall_cents=max(0, required - e.deposit_cents),
        single_name_utilization=Decimal(base_ead) / limit,
        probable_outflow=probable,
        ias37_provision_cents=provision,
        flags=early_warning_flags(e, params),
    )


def portfolio_liability(
    exposures: Sequence[MerchantExposure], params: ParameterSet, shifter: PdShifter | None = None
) -> list[MerchantLiability]:
    """Per-merchant results; flags the single-name layer (top N by NEAD or above threshold)."""
    results = [merchant_liability(e, params, shifter) for e in exposures]
    ia = params.get("individual_assessment")
    threshold = int(dec(ia["net_exposure_threshold_eur"]) * 100)
    ranked = sorted(results, key=lambda r: -r.waterfalls["base"].nead_cents)
    top = {r.exposure.merchant_id for r in ranked[: int(ia["top_n"])]}
    return [
        MerchantLiability(
            **{
                **r.__dict__,
                "individually_assessed": r.exposure.merchant_id in top
                or r.waterfalls["base"].nead_cents >= threshold,
            }
        )
        for r in results
    ]


def sector_utilization(
    results: Sequence[MerchantLiability], params: ParameterSet
) -> dict[str, Decimal]:
    """Base-scenario NEAD by merchant category / sector limit."""
    limits = params.get("merchant_limits")["sector_nead_eur"]
    totals: dict[str, int] = defaultdict(int)
    for r in results:
        totals[r.exposure.merchant_category] += r.waterfalls["base"].nead_cents
    return {
        cat: Decimal(total) / (Decimal(limits.get(cat, limits["default"])) * 100)
        for cat, total in sorted(totals.items())
    }
