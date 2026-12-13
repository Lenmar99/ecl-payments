"""Golden tests: PD horizon conversion, term structure and LGD selection."""

from decimal import Decimal as D

from engine.lgd import fi_lgd_key, scenario_lgd
from engine.params import ParameterSet
from engine.pd import cumulative_pd, marginal_pds, period_hazard


def test_twelve_month_horizon_returns_annual_pd() -> None:
    assert period_hazard(D("0.02"), 365, 365) == D("0.02")


def test_30_day_pd_constant_hazard() -> None:
    """1 - 0.98^(30/365) = 0.0016591186303..."""
    assert round(period_hazard(D("0.02"), 30, 365), 12) == D("0.001659118630")


def test_90_day_pd_grade_6() -> None:
    """1 - 0.992^(90/365) = 0.0019785755207..."""
    assert round(period_hazard(D("0.008"), 90, 365), 12) == D("0.001978575521")


def test_pd_edge_cases() -> None:
    assert period_hazard(D("0.02"), 0, 365) == 0
    assert period_hazard(D(1), 10, 365) == 1
    assert period_hazard(D(0), 10, 365) == 0


def test_marginal_and_cumulative_pd() -> None:
    """Marginal = S(t-1) x h(t): 0.02; 0.98 x 0.03 = 0.0294; 0.98 x 0.97 x 0.04 = 0.038024."""
    hz = [D("0.02"), D("0.03"), D("0.04")]
    assert marginal_pds(hz) == [D("0.02"), D("0.0294"), D("0.038024")]
    assert cumulative_pd(hz) == D("0.087424")


def test_lookup_tables(params: ParameterSet) -> None:
    assert params.grade_pd(5) == D("0.004")
    assert params.rating_pd("A") == D("0.0005")


def test_downturn_lgd_in_adverse_scenarios(params: ParameterSet) -> None:
    got = {
        s: scenario_lgd(params, "trade_receivables", s)
        for s in ("base", "upside", "downside", "severe")
    }
    assert got == {
        "base": D("0.85"),
        "upside": D("0.85"),
        "downside": D("0.92"),
        "severe": D("0.92"),
    }


def test_fi_lgd_key() -> None:
    assert fi_lgd_key("central_bank") == "central_bank"
    assert fi_lgd_key("commercial_bank") == "bank_senior_unsecured"
    assert fi_lgd_key("scheme") == "bank_senior_unsecured"


def test_parameter_hash_changes_with_values(params: ParameterSet) -> None:
    from tests.golden.conftest import make_params

    assert params.hash() == make_params().hash()
    assert params.hash() != make_params(credit_impaired_dpd=60).hash()
