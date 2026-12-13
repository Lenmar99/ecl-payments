"""Golden tests: the core ECL sum. Hand calculations in each docstring."""

from decimal import Decimal as D

import pytest

from engine.ecl import EclInput, ScenarioPath, expected_credit_loss, single_period

ONE_SCENARIO = {"base": D(1)}
WEIGHTS = {"base": D("0.50"), "upside": D("0.15"), "downside": D("0.30"), "severe": D("0.05")}


def test_single_period_pd_x_lgd_x_ead() -> None:
    """EAD 1,000,000.00 x PD 2% x LGD 45% = 9,000.00 EUR."""
    res = single_period(100_000_000, {"base": D("0.02")}, {"base": D("0.45")}, ONE_SCENARIO)
    assert res.ecl_cents == 900_000


def test_multi_period_survival_and_discounting() -> None:
    """Hazards 2%, 3%, 4%; LGD 50%; EAD 100k, 80k, 50k; r = 5% per period.
    t1: 0.02 x 0.5 x 100,000 / 1.05                   =   952.380952
    t2: 0.98 x 0.03 x 0.5 x 80,000 / 1.05^2 = 1,176 / 1.1025 = 1,066.666667
    t3: 0.98 x 0.97 x 0.04 x 0.5 x 50,000 / 1.05^3 = 950.6 / 1.157625 = 821.164021
    total = 2,840.211640 -> 2,840.21 EUR
    """
    res = expected_credit_loss(
        EclInput(
            ead_cents=[10_000_000, 8_000_000, 5_000_000],
            scenarios={"base": ScenarioPath([D("0.02"), D("0.03"), D("0.04")], [D("0.5")] * 3)},
            weights=ONE_SCENARIO,
            discount_rate=D("0.05"),
        )
    )
    assert res.ecl_cents == 284_021
    assert res.weighted_pd == D("0.087424")  # 1 - 0.98 x 0.97 x 0.96


def test_scenario_weighting() -> None:
    """EAD 250,000. PD base 1%, upside 0.8%, downside 2%, severe 5%.
    LGD 40% (base, upside), 60% downturn (downside, severe).
    base 1,000; upside 800; downside 3,000; severe 7,500
    0.5 x 1,000 + 0.15 x 800 + 0.3 x 3,000 + 0.05 x 7,500 = 500 + 120 + 900 + 375 = 1,895.00
    """
    pd = {"base": D("0.01"), "upside": D("0.008"), "downside": D("0.02"), "severe": D("0.05")}
    lgd = {"base": D("0.4"), "upside": D("0.4"), "downside": D("0.6"), "severe": D("0.6")}
    res = single_period(25_000_000, pd, lgd, WEIGHTS)
    assert res.ecl_cents == 189_500
    assert {s: r.ecl_cents for s, r in res.scenarios.items()} == {
        "base": D("100000.000"),
        "upside": D("80000.0000"),
        "downside": D("300000.00"),
        "severe": D("750000.00"),
    }


@pytest.mark.parametrize(
    ("ead_cents", "pd", "expected_cents"),
    [
        (100, D("0.125"), 6),  # 6.25 -> 6
        (104, D("0.125"), 6),  # 6.50 -> 6 (half to even)
        (120, D("0.125"), 8),  # 7.50 -> 8 (half to even)
        (300, D("0.125"), 19),  # 18.75 -> 19
    ],
)
def test_rounds_half_to_even_once(ead_cents: int, pd: D, expected_cents: int) -> None:
    """ECL = EAD x PD x 50%, rounded to whole cents, half to even."""
    res = single_period(ead_cents, {"base": pd}, {"base": D("0.5")}, ONE_SCENARIO)
    assert res.ecl_cents == expected_cents


def test_rejects_weights_not_summing_to_one() -> None:
    with pytest.raises(ValueError, match="sum to 1"):
        single_period(100, {"base": D("0.1")}, {"base": D("0.5")}, {"base": D("0.9")})


def test_rejects_out_of_range_inputs() -> None:
    with pytest.raises(ValueError):
        single_period(100, {"base": D("1.1")}, {"base": D("0.5")}, ONE_SCENARIO)
    with pytest.raises(ValueError):
        single_period(100, {"base": D("0.1")}, {"base": D("-0.1")}, ONE_SCENARIO)
    with pytest.raises(ValueError):
        single_period(-1, {"base": D("0.1")}, {"base": D("0.5")}, ONE_SCENARIO)
