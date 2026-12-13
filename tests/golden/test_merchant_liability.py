"""Golden tests: merchant potential liability (class 1, economic view) and negative
acquiring balances (class 4, merchant side).

Scenario weights 50/15/30/5; phi (pre-default volume) 1.3/1.2/1.4/1.6;
merchant LGD 90% base/upside, 95% downside/severe.
"""

from decimal import Decimal as D

from engine.issuing import NegativeBalance
from engine.merchant_liability import (
    EarlyWarningInputs,
    MerchantExposure,
    MethodStats,
    merchant_liability,
    portfolio_liability,
    sector_utilization,
)
from engine.negative_balances import negative_balance_ecl
from engine.params import ParameterSet

DAILY = 100_000_000  # 1,000,000 EUR a day in cents


def airline(**kw: object) -> MerchantExposure:
    """1,000,000/day on cards, 90 fulfilment days, chargebacks 0.15%, refunds 8%."""
    base = dict(
        merchant_id=1,
        merchant_category="travel_airlines",
        risk_tier="high",
        internal_rating=6,
        take_rate_bps=D("15"),
        watchlist=False,
        credit_event=None,
        methods=[MethodStats("card_ecom", DAILY, D("0.0015"), D("0.08"), 90)],
        avg_daily_settlement_cents=95_000_000,
        payables_held_cents=200_000_000,
        deposit_cents=1_000_000_000,
        guarantees_cents=0,
        letters_of_credit_cents=0,
    )
    return MerchantExposure(**{**base, **kw})  # type: ignore[arg-type]


def retailer() -> MerchantExposure:
    """Same 1,000,000/day, in store, nothing to deliver later: chargebacks 0.03%, refunds 3%."""
    return MerchantExposure(
        2,
        "retail",
        "low",
        6,
        D("15"),
        False,
        None,
        [MethodStats("card_pos", DAILY, D("0.0003"), D("0.03"), 0)],
        95_000_000,
        200_000_000,
        0,
        0,
        0,
    )


def test_gross_exposure_per_method(params: ParameterSet) -> None:
    """Base scenario:
    undelivered = 1,000,000 x 90 days x 1.3 x 100% claim share = 117,000,000
    chargebacks = 1,000,000 x 120-day window x 0.15% x 5 (high-risk uplift) = 900,000
    refunds     = 1,000,000 x 30-day return window x 8% x 1.5 = 3,600,000
    GEAD = 121,500,000 EUR"""
    r = merchant_liability(airline(), params)
    (m,) = r.methods["base"]
    assert (m.undelivered_cents, m.chargebacks_cents, m.refunds_cents) == (
        11_700_000_000,
        90_000_000,
        360_000_000,
    )
    assert r.waterfalls["base"].gead_cents == 12_150_000_000


def test_gross_to_net_waterfall(params: ParameterSet) -> None:
    """NEAD = 121,500,000 - payables 2,000,000 - deposit 10,000,000 - withheld 1 day of
    settlement 950,000 = 108,550,000 (base). Undelivered moves with phi:
    upside 99,550,000; downside 117,550,000; severe 135,550,000."""
    r = merchant_liability(airline(), params)
    w = r.waterfalls["base"]
    assert (w.payables_cents, w.deposit_cents, w.withheld_cents) == (
        200_000_000,
        1_000_000_000,
        95_000_000,
    )
    assert {s: x.nead_cents for s, x in r.waterfalls.items()} == {
        "base": 10_855_000_000,
        "upside": 9_955_000_000,
        "downside": 11_755_000_000,
        "severe": 13_555_000_000,
    }


def test_airline_far_above_in_store_retailer_of_equal_volume(params: ParameterSet) -> None:
    """Phase 4 acceptance. Retailer GEAD = 108,000 chargebacks + 1,350,000 refunds =
    1,458,000, fully covered by 2,000,000 payables: NEAD 0."""
    a, b = merchant_liability(airline(), params), merchant_liability(retailer(), params)
    assert b.waterfalls["base"].gead_cents == 145_800_000
    assert b.waterfalls["base"].nead_cents == 0
    assert a.waterfalls["base"].nead_cents > 50 * b.waterfalls["base"].gead_cents


def test_expected_loss(params: ParameterSet) -> None:
    """Horizon = max(90 fulfilment, 120 dispute window) = 120 days.
    PD = 1 - 0.992^(120/365) = 0.26372%.
    EL = PD x (0.5 x 0.9 x 108.55m + 0.15 x 0.9 x 99.55m + 0.3 x 0.95 x 117.55m
              + 0.05 x 0.95 x 135.55m) = 269,596.48 EUR
    In basis points of the 120 days' volume: 269,596.48 / 120,000,000 = 22.47 bps."""
    r = merchant_liability(airline(), params)
    assert r.horizon_days == 120
    assert r.el.ecl_cents == 26_959_648
    assert round(r.el_bps_of_volume, 2) == D("22.47")
    assert not r.probable_outflow and r.ias37_provision_cents == 0


def test_deposit_adequacy(params: ParameterSet) -> None:
    """Severe exposure before deposits = 148,500,000 - 2,000,000 - 950,000 = 145,550,000.
    Grade 6 appetite 25% -> required 36,387,500; held 10,000,000; shortfall 26,387,500."""
    r = merchant_liability(airline(), params)
    assert r.required_deposit_cents == 3_638_750_000
    assert r.deposit_shortfall_cents == 2_638_750_000


def test_ias37_provision_only_when_outflow_probable(params: ParameterSet) -> None:
    """Insolvent: PD 100%, provision = 0.5 x 0.9 x 108.55m + 0.15 x 0.9 x 99.55m
    + 0.3 x 0.95 x 117.55m + 0.05 x 0.95 x 135.55m = 102,227,125.00 EUR."""
    r = merchant_liability(airline(credit_event="insolvent"), params)
    assert r.probable_outflow
    assert r.ias37_provision_cents == 10_222_712_500
    assert r.el.ecl_cents == r.ias37_provision_cents


def test_push_payments_carry_no_exposure(params: ParameterSet) -> None:
    e = airline(methods=[MethodStats("bank_transfer", DAILY, D(0), D("0.08"), 90)])
    r = merchant_liability(e, params)
    assert r.waterfalls["base"].gead_cents == 0 and r.horizon_days == 0


def test_limits_and_single_name_layer(params: ParameterSet) -> None:
    """108.55m / 500m single-name limit = 21.71%; airline sector limit 300m -> 36.18%."""
    rs = portfolio_liability([airline(), retailer()], params)
    assert rs[0].single_name_utilization == D("0.2171")
    assert rs[0].individually_assessed  # above the 5m threshold
    util = sector_utilization(rs, params)
    assert round(util["travel_airlines"], 4) == D("0.3618")
    assert util["retail"] == 0


def test_early_warning_flags(params: ParameterSet) -> None:
    ew = EarlyWarningInputs(
        volume_recent_daily=D(160),
        volume_prior_daily=D(100),
        chargeback_ratio_recent=D("0.003"),
        chargeback_ratio_prior=D("0.002"),
        fulfilment_recent=D(110),
        fulfilment_prior=D(90),
        negative_balance_days=10,
    )
    r = merchant_liability(airline(early_warning=ew, watchlist=True), params)
    assert r.flags == (
        "volume_spike",
        "chargebacks_rising",
        "fulfilment_lengthening",
        "negative_balance",
        "watchlist",
    )
    assert merchant_liability(airline(), params).flags == ()


def test_negative_acquiring_balance(params: ParameterSet) -> None:
    """5,000 EUR, grade 6, lifetime 180 days: PD = 1 - 0.992^(180/365);
    weighted LGD 0.65 x 0.90 + 0.35 x 0.95 = 0.9175 -> 18.14 EUR.
    120 days past due (credit-impaired): 5,000 x 0.9175 = 4,587.50 EUR."""
    rows = [
        NegativeBalance(1, 1, 500_000, 10, 6, False, "active", None),
        NegativeBalance(2, 1, 500_000, 120, 6, False, "active", None),
    ]
    a, b = negative_balance_ecl(rows, params)
    assert (a.result.ecl_cents, a.stage) == (1_814, None)
    assert (b.result.ecl_cents, b.stage) == (458_750, 3)
