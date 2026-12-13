"""Golden tests: trade receivables (class 3), provision matrix and individual assessment.

Weighted forward-looking factor = 0.5 x 1.0 + 0.15 x 0.9 + 0.3 x 1.25 + 0.05 x 1.6 = 1.09
"""

from decimal import Decimal as D

from engine.params import ParameterSet
from engine.receivables import Receivable, provision_rate, trade_receivables_ecl
from tests.golden.conftest import make_params


def inv(
    rid: int = 1,
    cp: int = 10,
    eur: int = 10_000,
    dpd: int = 45,
    bucket: str = "31-60",
    segment: str = "mid_market",
    rating: int = 6,
    status: str = "active",
    watch: bool = False,
) -> Receivable:
    return Receivable(rid, cp, eur * 100, dpd, bucket, segment, rating, status, watch)


def test_matrix_mid_market_31_60(params: ParameterSet) -> None:
    """10,000 x 2% x 1.0 x 1.09 = 218.00 EUR."""
    (r,) = trade_receivables_ecl([inv()], params)
    assert r.method == "collective"
    assert r.result.ecl_cents == 21_800
    assert r.receivable.amount_cents == 1_000_000


def test_matrix_segment_multiplier(params: ParameterSet) -> None:
    """Enterprise: 10,000 x 2% x 0.8 x 1.09 = 174.40 EUR."""
    (r,) = trade_receivables_ecl([inv(segment="enterprise")], params)
    assert r.result.ecl_cents == 17_440


def test_matrix_rate_per_scenario(params: ParameterSet) -> None:
    rates = {
        s: provision_rate(params, "31-60", "mid_market", s)
        for s in ("base", "upside", "downside", "severe")
    }
    assert rates == {
        "base": D("0.020"),
        "upside": D("0.0180"),
        "downside": D("0.02500"),
        "severe": D("0.0320"),
    }


def test_matrix_rate_capped_at_100_percent() -> None:
    """181-365, SMB, severe factor 3.0: 0.40 x 1.3 x 3.0 = 1.56 -> capped at 1.
    Rates: base 0.52, upside 0.468, downside 0.65, severe 1.0. On 1,000 EUR:
    0.5 x 520 + 0.15 x 468 + 0.3 x 650 + 0.05 x 1,000 = 260 + 70.2 + 195 + 50 = 575.20
    """
    p = make_params(
        provision_matrix_forward_looking={
            "base": 1.0,
            "upside": 0.9,
            "downside": 1.25,
            "severe": 3.0,
        }
    )
    (r,) = trade_receivables_ecl([inv(eur=1_000, dpd=200, bucket="181-365", segment="smb")], p)
    assert provision_rate(p, "181-365", "smb", "severe") == 1
    assert r.result.ecl_cents == 57_520
    assert r.credit_impaired


def test_365_plus_is_fully_provisioned_and_due_for_write_off(params: ParameterSet) -> None:
    """Base rate 100% stays 100% in every scenario (even upside 0.9): ECL = 2,500.00."""
    (r,) = trade_receivables_ecl([inv(eur=2_500, dpd=400, bucket="365+")], params)
    assert r.result.ecl_cents == 250_000
    assert r.write_off_due and r.credit_impaired and r.stage == 3


def test_individual_assessment_above_threshold(params: ParameterSet) -> None:
    """400,000 EUR >= 250,000 threshold. Grade 6: PD_90d = 1 - 0.992^(90/365) = 0.00197857552.
    Weighted LGD = 0.65 x 0.85 + 0.35 x 0.92 = 0.8745.
    ECL = 400,000 x 0.00197857552 x 0.8745 = 692.11 EUR.
    """
    (r,) = trade_receivables_ecl([inv(eur=400_000, dpd=0, bucket="current")], params)
    assert r.method == "individual"
    assert r.result.ecl_cents == 69_211
    assert not r.credit_impaired


def test_individual_threshold_aggregates_the_counterparty(params: ParameterSet) -> None:
    """Two invoices of 150,000 for one merchant = 300,000 >= threshold: both individual."""
    rows = [inv(rid=1, eur=150_000), inv(rid=2, eur=150_000)]
    assert {r.method for r in trade_receivables_ecl(rows, params)} == {"individual"}


def test_offboarded_counterparty_is_credit_impaired(params: ParameterSet) -> None:
    """PD = 100%: ECL = 400,000 x 0.8745 = 349,800.00 EUR."""
    (r,) = trade_receivables_ecl(
        [inv(eur=400_000, dpd=0, bucket="current", status="offboarded")], params
    )
    assert r.method == "individual" and r.credit_impaired
    assert r.result.ecl_cents == 34_980_000


def test_cross_default_within_individual_counterparty(params: ParameterSet) -> None:
    """Watchlist merchant: one invoice 120 days past due makes every invoice PD 100%.
    Current invoice of 1,000: 1,000 x 0.8745 = 874.50 EUR."""
    rows = [
        inv(rid=1, eur=1_000, dpd=0, bucket="current", watch=True),
        inv(rid=2, eur=1_000, dpd=120, bucket="91-180", watch=True),
    ]
    res = trade_receivables_ecl(rows, params)
    assert [r.result.ecl_cents for r in res] == [87_450, 87_450]
