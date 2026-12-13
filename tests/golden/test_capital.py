"""Golden tests: Capital (class 2). Weighted Capital LGD = 0.65 x 0.70 + 0.35 x 0.80 = 0.735.

Advances are built on reporting date R = 2026-06-30 with one history row per day.
EAD_t = outstanding - forward pace x days elapsed; discount factor = g^-(days to end of
period), g = (total / amount)^(1 / expected term days).
"""

from datetime import date, timedelta
from decimal import Decimal as D

from engine.capital import (
    Advance,
    RepaymentHistory,
    assign_stage,
    behavioural_pd,
    capital_ecl,
    ecl_at_stage,
    repayment_signals,
)
from engine.params import ParameterSet

R = date(2026, 6, 30)


def advance(
    amount: int = 10_000,
    fee: int = 1_000,
    term: int = 220,
    age: int = 99,
    pace: int = 50,
    rating: int = 5,
    orig_rating: int = 5,
    watch: bool = False,
    status: str = "active",
    event: str | None = None,
) -> Advance:
    return Advance(
        1,
        1,
        amount * 100,
        fee * 100,
        R - timedelta(days=age),
        pace * 100,
        term,
        rating,
        orig_rating,
        watch,
        status,
        event,
    )


def history(age: int, collected: list[int], sales: list[int]) -> RepaymentHistory:
    """collected/sales in EUR per day, oldest first, one entry per day from origination to R."""
    assert len(collected) == len(sales) == age + 1
    dates = [R - timedelta(days=age - i) for i in range(age + 1)]
    return RepaymentHistory(dates, [c * 100 for c in collected], [s * 100 for s in sales])


def run(adv: Advance, hist: RepaymentHistory, p: ParameterSet):  # type: ignore[no-untyped-def]
    (r,) = capital_ecl([(adv, hist)], R, p)
    return r


def test_performing_advance_stage_1(params: ParameterSet) -> None:
    """10,000 + 1,000 fee, 50/day for 100 days: collected 5,000, outstanding 6,000.
    Pace ratio 1, sales flat -> PD = grade 5 = 0.4%. Life = 6,000 / 50 = 120 days.
    Four 30-day periods, EAD 6,000 / 4,500 / 3,000 / 1,500; h = 1 - 0.996^(30/365);
    g = 1.1^(1/220). ECL = 0.735 x sum S x h x EAD x g^-30t = 3.54 EUR."""
    r = run(advance(), history(99, [50] * 100, [1_000] * 100), params)
    assert r.stage == 1 and r.triggers == ()
    assert r.signals.outstanding_cents == 600_000
    assert r.signals.pace_ratio == 1 and r.signals.sales_ratio == 1
    assert round(r.pd_12m, 20) == round(params.grade_pd(5), 20)
    assert (r.life_days, r.horizon_days) == (120, 120)
    assert r.result.ecl_cents == 354


def _pace_deficit_case() -> tuple[Advance, RepaymentHistory]:
    """50,000 + 5,000 fee, term 275 (expected pace 200/day), 120 days old.
    Origination day: nothing; 90 days at 200/day; last 30 days at 40/day.
    Collected 18,000 + 1,200 = 19,200; outstanding 35,800. Pace ratio 1,200 / 6,000 = 0.2."""
    adv = advance(amount=50_000, fee=5_000, term=275, age=120, pace=200)
    return adv, history(120, [0] + [200] * 90 + [40] * 30, [2_000] * 121)


def test_pace_deficit_moves_to_stage_2_lifetime(params: ParameterSet) -> None:
    """PD: logit(PD) = logit(0.004) + 1.5 x (1 - 0.2) -> PD = 1.3158352%,
    > 2 x 0.4% and > 1% floor, so pd_doubled fires too.
    Forward pace 40/day -> life 35,800 / 40 = 895 days, capped at 540 (18 periods of 30).
    Lifetime ECL: hazards 1 - (1 - 0.013158352)^(30/365), EAD 35,800 - 1,200 x (t - 1),
    g = 1.1^(1/275), x 0.735 = 336.17 EUR."""
    adv, hist = _pace_deficit_case()
    r = run(adv, hist, params)
    assert r.signals.outstanding_cents == 3_580_000
    assert r.signals.pace_ratio == D("0.2")
    assert round(r.pd_12m, 9) == D("0.013158352")
    assert r.stage == 2
    assert r.triggers == ("pace_deficit", "pd_doubled")
    assert (r.life_days, r.horizon_days) == (540, 540)
    assert r.result.ecl_cents == 33_617


def test_ecl_rises_at_stage_transfer(params: ParameterSet) -> None:
    """Same advance and PD, 12-month horizon instead (12 x 30 days + 5 days) = 264.51 EUR,
    against 336.17 EUR lifetime."""
    adv, hist = _pace_deficit_case()
    s = repayment_signals(adv, hist, R, params)
    pd = behavioural_pd(adv, s, params)
    stage1, _, h1 = ecl_at_stage(adv, s, pd, 1, params)
    stage2, _, h2 = ecl_at_stage(adv, s, pd, 2, params)
    assert (h1, h2) == (365, 540)
    assert stage1.ecl_cents == 26_451
    assert stage2.ecl_cents == 33_617


def test_stage_3_lgd_times_outstanding(params: ParameterSet) -> None:
    """20,000 + 2,000 fee, 10,000 collected long ago, nothing for 100 days.
    PD = 100%: ECL = 12,000 x 0.735 = 8,820.00 EUR; interest on net carrying amount."""
    age = 150
    collected = [200] * 50 + [0] * 101
    r = run(
        advance(amount=20_000, fee=2_000, term=110, age=age, pace=200),
        history(age, collected, [0] * 151),
        params,
    )
    assert r.stage == 3 and "no_repayment_90d" in r.triggers
    assert r.result.ecl_cents == 882_000
    assert r.interest_on_net_carrying_amount


def test_ecl_rises_along_a_deterioration_path(params: ParameterSet) -> None:
    """Performing -> pace deficit -> no repayment 30 days -> no repayment 90 days."""
    adv = advance(amount=50_000, fee=5_000, term=275, age=200, pace=200, rating=6, orig_rating=6)
    paths = {
        "performing": [200] * 201,
        "pace_deficit": [200] * 171 + [60] * 30,
        "no_pay_45": [200] * 156 + [0] * 45,
        "no_pay_95": [200] * 106 + [0] * 95,
    }
    results = {k: run(adv, history(200, v, [2_000] * 201), params) for k, v in paths.items()}
    stages = [r.stage for r in results.values()]
    assert stages == [1, 2, 2, 3]
    ecl = [r.result.ecl_cents for r in results.values()]
    assert ecl == sorted(ecl) and len(set(ecl)) == 4, ecl


def test_assign_stage_reads_pd_against_origination(params: ParameterSet) -> None:
    adv = advance(rating=7, orig_rating=5)
    s = repayment_signals(adv, history(99, [50] * 100, [1_000] * 100), R, params)
    assert assign_stage(adv, s, params.grade_pd(7), params) == (2, ("pd_doubled",))
