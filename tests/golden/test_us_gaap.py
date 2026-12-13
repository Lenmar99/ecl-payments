"""Golden tests: US GAAP basis (CECL, ASC 326; ASC 450 for merchant liability).

Forecast period F = 365 days, straight-line reversion over R = 180 days to the long-run PD.
Capital LGD weighted 0.735; bank LGD weighted 0.5025 (as in test_capital / test_counterparty).
Hand calculations: the same period sums as test_capital, with the per-period annual PD
w(e) x PD_forecast + (1 - w(e)) x PD_long-run, e = days elapsed at the start of the period.
"""

from decimal import Decimal as D

from engine.capital import capital_ecl
from engine.commitments import CapitalOffer, commitment_ecl
from engine.counterparty import FiExposure
from engine.issuing import NegativeBalance, issuing_ecl
from engine.merchant_liability import merchant_liability
from engine.params import ParameterSet
from engine.pd import reversion_weight, reverted_annual_pd
from engine.scenarios import PdShifter
from engine.us_gaap import (
    asc450_accrual_cents,
    capital_us_gaap,
    cash_us_gaap,
    issuing_us_gaap,
    offers_us_gaap,
)
from tests.golden.test_capital import R, _pace_deficit_case, advance, history
from tests.golden.test_merchant_liability import airline


class DoublePd(PdShifter):
    """Forecast PD = 2 x long-run PD in every scenario (a stand-in for a macro shift)."""

    def pd(self, pd_base: D, region: str = "", category: str = "") -> dict[str, D]:
        return dict.fromkeys(self.params.scenario_weights(), 2 * pd_base)


def test_reversion_weight() -> None:
    """1 before and at the end of F, straight-line to 0 over R, then 0."""
    w = [reversion_weight(e, 365, 180) for e in (0, 364, 365, 455, 545, 600)]
    assert w == [1, 1, 1, D("0.5"), 0, 0]
    assert reversion_weight(400, 365, 0) == 0
    assert reverted_annual_pd(D("0.02"), D("0.01"), 455, 365, 180) == D("0.015")


def test_capital_lifetime_from_day_one(params: ParameterSet) -> None:
    """Performing advance (stage 1 under IFRS 9): 100,000 + 10,000 fee, term 500, 220/day for
    100 days -> outstanding 88,000, life 88,000 / 220 = 400 days.
    IFRS 9: 12 months (12 x 30 + 5 days) = 146.14 EUR. US GAAP: all 400 days = 147.94 EUR."""
    adv = advance(amount=100_000, fee=10_000, term=500, pace=220)
    hist = history(99, [220] * 100, [2_000] * 100)
    (ifrs,) = capital_ecl([(adv, hist)], R, params)
    (gaap,) = capital_us_gaap([(adv, hist)], R, params)
    assert ifrs.stage == 1 and (ifrs.life_days, ifrs.horizon_days) == (400, 365)
    assert ifrs.result.ecl_cents == 14_614
    assert gaap.stage == 1 and gaap.horizon_days == 400
    assert gaap.result.ecl_cents == 14_794


def test_capital_without_macro_shift_equals_ifrs_lifetime(params: ParameterSet) -> None:
    """Pace-deficit advance (IFRS 9 stage 2, 336.17 EUR): with no macro shift the forecast and
    long-run PDs are equal, so reversion changes nothing."""
    adv, hist = _pace_deficit_case()
    (gaap,) = capital_us_gaap([(adv, hist)], R, params)
    assert gaap.horizon_days == 540
    assert gaap.result.ecl_cents == 33_617


def test_capital_reverts_after_forecast_period(params: ParameterSet) -> None:
    """Same advance, forecast PD 2 x 1.3158352% in every scenario.
    Periods starting at 0..360 days use 2 x PD; at 390, 420, ... the weight falls by 30/180
    a period to 0 from 545 days. 644.95 EUR, against 671.33 EUR with no reversion
    (IFRS 9 lifetime with the shift held for the whole life)."""
    adv, hist = _pace_deficit_case()
    shift = DoublePd(params)
    (gaap,) = capital_us_gaap([(adv, hist)], R, params, shift)
    (ifrs,) = capital_ecl([(adv, hist)], R, params, shift)
    assert gaap.result.ecl_cents == 64_495
    assert ifrs.stage == 2 and ifrs.result.ecl_cents == 67_133


def test_capital_impaired_as_stage_3(params: ParameterSet) -> None:
    """No repayment for 100 days: PD 100%, 12,000 x 0.735 = 8,820.00 EUR on both bases."""
    adv = advance(amount=20_000, fee=2_000, term=110, age=150, pace=200)
    (gaap,) = capital_us_gaap([(adv, history(150, [200] * 50 + [0] * 101, [0] * 151))], R, params)
    assert gaap.stage == 3 and gaap.result.ecl_cents == 882_000


def test_issuing_lifetime_for_every_balance(params: ParameterSet) -> None:
    """Grade 5, 10,000 EUR, current: IFRS 9 stage 1 runs min(365, 180) = 180 days, the
    balance's expected life, so both bases agree: 1 - 0.996^(180/365) = 0.1974606%,
    x (0.65 x 0.85 + 0.35 x 0.92 = 0.8745) x 10,000 = 17.2679 -> 17.27 EUR.
    A balance 40 days in arrears (IFRS 9 stage 2) has the same lifetime measure and no
    stage under US GAAP."""
    rows = [
        NegativeBalance(1, 1, 1_000_000, 0, 5, False, "active", None),
        NegativeBalance(2, 1, 1_000_000, 40, 5, False, "active", None),
    ]
    ifrs = issuing_ecl(rows, params)
    gaap = issuing_us_gaap(rows, params)
    assert [r.stage for r in ifrs] == [1, 2]
    assert [r.stage for r in gaap] == [1, 1]
    assert [r.result.ecl_cents for r in gaap] == [r.result.ecl_cents for r in ifrs] == [1_727] * 2


def test_cash_contractual_life_and_zero_loss(params: ParameterSet) -> None:
    """A-rated commercial bank, 100,000,000 EUR over 30 days:
    PD = 1 - 0.9995^(30/365) = 0.00411053%; x 0.5025 x 100m = 2,065.54 EUR
    (IFRS 9, 12 months: 25,125.00 EUR). Central bank: zero-loss expectation."""
    rows = [
        FiExposure(1, 1, "cash", "commercial_bank", "A", 10_000_000_000, 0),
        FiExposure(2, 2, "cash", "central_bank", "AAA", 900_000_000_000, 0),
        FiExposure(3, 3, "settlement", "scheme", "AA-", 5_000_000_000, 2),
    ]
    bank, central = cash_us_gaap(rows, params)
    assert (bank.horizon_days, bank.result.ecl_cents) == (30, 206_554)
    assert central.zero_loss and central.result.ecl_cents == 0


def test_cancellable_offers_carry_no_allowance(params: ParameterSet) -> None:
    """Undrawn offer 100,000 EUR, CCF 50%: IFRS 9 12-month ECL > 0; US GAAP 0."""
    offer = CapitalOffer(1, 1, 10_000_000, D("0.5"), 5, False, "active", None)
    (ifrs,) = commitment_ecl([offer], params)
    (gaap,) = offers_us_gaap([offer], [ifrs.ead_cents], [ifrs.result], params)
    assert ifrs.result.ecl_cents > 0
    assert gaap.cancellable and gaap.ead_cents == 0 and gaap.result.ecl_cents == 0


def test_asc450_low_end_when_probable(params: ParameterSet) -> None:
    """Insolvent airline, NEAD 108.55m / 99.55m / 117.55m / 135.55m (base, upside, downside,
    severe). IAS 37: weighted 102,227,125.00 EUR. ASC 450 low end: min(0.9 x 108.55m,
    0.9 x 99.55m, 0.95 x 117.55m, 0.95 x 135.55m) = 0.9 x 99.55m = 89,595,000.00 EUR."""
    r = merchant_liability(airline(credit_event="insolvent"), params)
    assert r.ias37_provision_cents == 10_222_712_500
    assert asc450_accrual_cents(r, params) == 8_959_500_000


def test_asc450_needs_likely_loss(params: ParameterSet) -> None:
    """Under fraud investigation: probable under IAS 37 (provision booked), not yet likely
    to occur under ASC 450 (no accrual)."""
    r = merchant_liability(airline(credit_event="fraud_investigation"), params)
    assert r.ias37_provision_cents > 0
    assert asc450_accrual_cents(r, params) == 0
