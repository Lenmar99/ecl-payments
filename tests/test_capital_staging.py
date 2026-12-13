"""Phase 3 acceptance: each stage trigger fires on a test case (docs/ecl-concept.md, Staging)."""

import pytest

from engine.capital import capital_ecl
from engine.params import ParameterSet
from tests.golden.conftest import make_params
from tests.golden.test_capital import R, advance, history


@pytest.fixture
def params() -> ParameterSet:
    return make_params()


def stage_of(p: ParameterSet, adv=None, collected=None, sales=None, age=120):  # type: ignore[no-untyped-def]
    adv = adv or advance(
        amount=50_000, fee=5_000, term=275, age=age, pace=200, rating=3, orig_rating=3
    )
    collected = collected if collected is not None else [200] * (age + 1)
    sales = sales if sales is not None else [2_000] * (age + 1)
    (r,) = capital_ecl([(adv, history(age, collected, sales))], R, p)
    return r.stage, r.triggers


def test_performing_is_stage_1(params: ParameterSet) -> None:
    assert stage_of(params) == (1, ())


def test_pace_below_half_of_expected_for_30_days(params: ParameterSet) -> None:
    """Grade 3 keeps the behavioural PD under the 1% floor, so only the pace trigger fires."""
    assert stage_of(params, collected=[200] * 91 + [90] * 30) == (2, ("pace_deficit",))


def test_pace_at_exactly_half_does_not_trigger(params: ParameterSet) -> None:
    assert stage_of(params, collected=[200] * 91 + [100] * 30) == (1, ())


def test_no_repayment_for_30_days(params: ParameterSet) -> None:
    stage, triggers = stage_of(params, collected=[200] * 86 + [0] * 35)
    assert stage == 2 and "no_repayment_30d" in triggers


def test_no_repayment_29_days_is_not_yet_stage_2_for_that_trigger(params: ParameterSet) -> None:
    _, triggers = stage_of(params, collected=[200] * 92 + [0] * 29)
    assert "no_repayment_30d" not in triggers


def test_sales_down_40_percent_vs_prior_90_days(params: ParameterSet) -> None:
    """Sales halve in the last 30 days; holdback halves with them (pace ratio 0.5: no pace
    trigger), so only the sales trigger fires."""
    sales = [2_000] * 91 + [1_000] * 30
    collected = [200] * 91 + [100] * 30
    assert stage_of(params, collected=collected, sales=sales) == (2, ("sales_drop",))


def test_sales_down_30_percent_does_not_trigger(params: ParameterSet) -> None:
    sales = [2_000] * 91 + [1_400] * 30
    collected = [200] * 91 + [140] * 30
    assert stage_of(params, collected=collected, sales=sales) == (1, ())


def test_pd_doubled_since_origination_above_floor(params: ParameterSet) -> None:
    adv = advance(amount=50_000, fee=5_000, term=275, age=120, pace=200, rating=7, orig_rating=5)
    assert stage_of(params, adv=adv) == (2, ("pd_doubled",))


def test_pd_doubled_below_floor_does_not_trigger(params: ParameterSet) -> None:
    """0.1% -> 0.4% is a 4x increase but stays under the 1% absolute floor."""
    adv = advance(amount=50_000, fee=5_000, term=275, age=120, pace=200, rating=5, orig_rating=3)
    assert stage_of(params, adv=adv) == (1, ())


def test_watchlist(params: ParameterSet) -> None:
    adv = advance(
        amount=50_000, fee=5_000, term=275, age=120, pace=200, rating=3, orig_rating=3, watch=True
    )
    assert stage_of(params, adv=adv) == (2, ("watchlist",))


def test_no_repayment_for_90_days_is_stage_3(params: ParameterSet) -> None:
    stage, triggers = stage_of(params, collected=[200] * 30 + [0] * 91)
    assert stage == 3 and triggers == ("no_repayment_90d",)


@pytest.mark.parametrize(
    ("status", "event", "trigger"),
    [
        ("offboarded", None, "offboarded"),
        ("active", "insolvent", "insolvent"),
        ("active", "fraud_investigation", "fraud_investigation"),
    ],
)
def test_merchant_events_are_stage_3(
    params: ParameterSet, status: str, event: str | None, trigger: str
) -> None:
    adv = advance(
        amount=50_000,
        fee=5_000,
        term=275,
        age=120,
        pace=200,
        rating=3,
        orig_rating=3,
        status=status,
        event=event,
    )
    assert stage_of(params, adv=adv) == (3, (trigger,))


def test_young_advance_without_history_stays_stage_1(params: ParameterSet) -> None:
    """20 days old, nothing collected yet: too young for the 30-day pace and payment tests."""
    assert stage_of(params, collected=[0] * 21, sales=[2_000] * 21, age=20) == (1, ())
