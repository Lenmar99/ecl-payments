"""Golden tests: cash at banks (class 6) and settlement receivables from
financial institutions (class 4). Weighted bank LGD = 0.65 x 0.45 + 0.35 x 0.60 = 0.5025."""

from engine.counterparty import FiExposure, counterparty_ecl
from engine.params import ParameterSet


def fi(kind: str, fi_type: str, rating: str, eur: int, days: int = 0) -> FiExposure:
    return FiExposure(1, 1, kind, fi_type, rating, eur * 100, days)


def test_commercial_bank_12_month(params: ParameterSet) -> None:
    """A-rated, 100,000,000 EUR, PD 0.05%, 12 months.
    base/upside 100m x 0.0005 x 0.45 = 22,500; downside/severe x 0.60 = 30,000.
    0.65 x 22,500 + 0.35 x 30,000 = 25,125.00 EUR."""
    (r,) = counterparty_ecl([fi("cash", "commercial_bank", "A", 100_000_000)], params)
    assert r.result.ecl_cents == 2_512_500
    assert r.low_credit_risk and r.stage == 1 and r.horizon_days == 365


def test_central_bank_has_zero_loss(params: ParameterSet) -> None:
    (r,) = counterparty_ecl([fi("cash", "central_bank", "AAA", 9_000_000_000)], params)
    assert r.result.ecl_cents == 0


def test_sub_investment_grade_loses_low_credit_risk_exemption(params: ParameterSet) -> None:
    """BB: PD 0.70% x 0.5025 x 10,000,000 = 35,175.00 EUR, stage 2."""
    (r,) = counterparty_ecl([fi("cash", "commercial_bank", "BB", 10_000_000)], params)
    assert not r.low_credit_risk and r.stage == 2
    assert r.result.ecl_cents == 3_517_500


def test_floor_rating_is_inclusive(params: ParameterSet) -> None:
    (r,) = counterparty_ecl([fi("cash", "commercial_bank", "BBB-", 1_000)], params)
    assert r.low_credit_risk


def test_settlement_receivable_days_to_settlement(params: ParameterSet) -> None:
    """Scheme AA-, 50,000,000 EUR due in 2 days.
    PD_2d = 1 - 0.9998^(2/365) = 0.00000109599941.
    50,000,000 x 0.00000109599941 x 0.5025 = 27.54 EUR."""
    (r,) = counterparty_ecl([fi("settlement", "scheme", "AA-", 50_000_000, days=2)], params)
    assert r.exposure_class == "settlement_receivables_fi"
    assert r.horizon_days == 2
    assert r.result.ecl_cents == 2_754


def test_overdue_settlement_uses_one_day_minimum(params: ParameterSet) -> None:
    (r,) = counterparty_ecl([fi("settlement", "scheme", "AA-", 1_000, days=0)], params)
    assert r.horizon_days == 1
