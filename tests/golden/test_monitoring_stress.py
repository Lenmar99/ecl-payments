"""Golden tests: monitoring statistics, sensitivities and stress (phase 8).
Hand calculations in each docstring; binomial and Jeffreys values computed independently
(exact sum and Simpson integration of the Beta density), not with scipy."""

from decimal import Decimal as D

import pytest

from engine.monitoring import (
    Backtest,
    auc,
    bin_shares,
    calibrate_grade,
    gini,
    psi,
    psi_status,
)
from engine.scenarios import MacroPaths
from engine.sensitivity import ScenarioRow, sensitivities, shifted_weights
from engine.stress import (
    ScenarioExposure,
    StressLine,
    defaulted_ecl,
    loss_against_capital,
    shock_sector,
)

W = {"base": D("0.50"), "upside": D("0.15"), "downside": D("0.30"), "severe": D("0.05")}


def test_auc_and_gini() -> None:
    """Defaulters 0.2 and 0.4 vs non-defaulters 0.1 and 0.3: pairs won 3 of 4 -> AUC 0.75,
    Gini 0.5."""
    assert auc([0.1, 0.2, 0.3, 0.4], [False, True, False, True]) == 0.75
    assert gini([0.1, 0.2, 0.3, 0.4], [False, True, False, True]) == 0.5


def test_auc_counts_ties_as_half() -> None:
    """Defaulter 0.2 vs 0.1 (win) and 0.2 (tie = 1/2): 1.5 / 2 = 0.75."""
    assert auc([0.1, 0.2, 0.2], [False, True, False]) == 0.75


def test_auc_needs_both_outcomes() -> None:
    with pytest.raises(ValueError):
        auc([0.1, 0.2], [False, False])


def test_psi() -> None:
    """Expected 50/50, actual 60/40: 0.1 x ln(1.2) + (-0.1) x ln(0.8) = 0.0405465."""
    assert psi([0.5, 0.5], [0.6, 0.4]) == pytest.approx(0.0405465108, abs=1e-9)
    assert psi([1, 1], [1, 1]) == 0
    assert psi_status(0.05, 0.10, 0.25) == "stable"
    assert psi_status(0.15, 0.10, 0.25) == "watch"
    assert psi_status(0.30, 0.10, 0.25) == "redevelop"


def test_bin_shares() -> None:
    assert bin_shares([1, 2, 3, 4], [2]) == [0.5, 0.5]


def test_binomial_and_jeffreys() -> None:
    """100 merchants, 3 defaults, predicted 1%.
    Binomial P(X >= 3) = 1 - (0.99^100 + 100 x 0.01 x 0.99^99 + 4,950 x 0.0001 x 0.99^98)
                       = 0.0793732
    Jeffreys P(PD <= 1% | Beta(3.5, 97.5)) = 0.0393245 (Simpson integration)
    Binomial passes at 95%, Jeffreys fails -> the grade fails."""
    c = calibrate_grade("7", 100, 3, 0.01)
    assert c.binomial_p == pytest.approx(0.0793732023, abs=1e-8)
    assert c.jeffreys_p == pytest.approx(0.0393245047, abs=1e-6)
    assert c.observed_rate == 0.03
    assert c.fails(0.95)
    assert not calibrate_grade("1", 100, 1, 0.01).fails(0.95)


def test_backtest_variance() -> None:
    b = Backtest("trade", expected=100.0, realised=125.0)
    assert b.variance == pytest.approx(0.25)
    assert b.needs_explanation(0.20)
    assert not Backtest("trade", 100.0, 115.0).needs_explanation(0.20)


def rows(pd_: str, lgd: dict[str, str], ecl: dict[str, int]) -> list[ScenarioRow]:
    return [ScenarioRow("x", s, D(pd_), D(lgd[s]), ecl[s]) for s in W]


ECL = {"base": 100, "upside": 80, "downside": 300, "severe": 750}  # weighted 189.5 cents
LGD = {"base": "0.4", "upside": "0.4", "downside": "0.6", "severe": "0.6"}


def by(out: list, driver: str, shock: str) -> int:  # type: ignore[type-arg]
    return next(s.ecl_cents for s in out if s.driver == driver and s.shock == D(shock))


def test_sensitivities() -> None:
    """Weighted ECL 189.5. PD or LGD +10%: 208.45 -> 208; -10%: 170.55 -> 171.
    Adverse weights +10%: downside 0.33, severe 0.055, base 0.465:
      46.5 + 12 + 99 + 41.25 = 198.75 -> 199; -10%: 53.5 + 12 + 81 + 33.75 = 180.25 -> 180."""
    out = sensitivities(rows("0.01", LGD, ECL), W, D("0.10"))
    assert (by(out, "pd", "0.10"), by(out, "pd", "-0.10")) == (208, 171)
    assert (by(out, "lgd", "0.10"), by(out, "lgd", "-0.10")) == (208, 171)
    assert (by(out, "adverse_weights", "0.10"), by(out, "adverse_weights", "-0.10")) == (199, 180)
    assert shifted_weights(W, D("0.10"))["base"] == D("0.465")


def test_sensitivity_caps_at_100_percent() -> None:
    """PD 100% (credit-impaired): PD shock changes nothing; LGD 50% -> +10%: 550.
    PD 95%: +10% capped at 1/0.95: 500 x 1.0526316 = 526.32 -> 526."""
    flat = {s: 500 for s in W}
    half = {s: "0.5" for s in W}
    out = sensitivities(rows("1", half, flat), W, D("0.10"))
    assert by(out, "pd", "0.10") == 500 and by(out, "lgd", "0.10") == 550
    assert by(sensitivities(rows("0.95", half, flat), W, D("0.10")), "pd", "0.10") == 526


def test_single_name_failure() -> None:
    """EAD 100.00 EUR, LGD 40% (base, upside), 60% (downside, severe):
    0.65 x 0.4 + 0.35 x 0.6 = 0.47 -> 47.00 EUR."""
    e = ScenarioExposure("trade_receivables", 1, {s: D(v) for s, v in LGD.items()}, 10_000, 12)
    assert defaulted_ecl(e, W) == 4_700


def test_sector_shock_and_loss_against_capital() -> None:
    macro = MacroPaths({("base", "emea"): [{"airline_index": D(100), "retail_index": D(100)}]})
    shocked = shock_sector(macro, "airline_index", D(30))
    q = shocked.paths[("base", "emea")][0]
    assert (q["airline_index"], q["retail_index"]) == (D(70), D(100))
    lines = [StressLine("a", 1_000, 1_600), StressLine("b", 500, 900)]  # +600 +400
    assert loss_against_capital(lines, 10_000) == D("0.1")
