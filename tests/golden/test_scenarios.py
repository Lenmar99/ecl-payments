"""Golden tests: macro satellite model and probability-weighted scenarios.

EMEA long-run means: GDP 1.3, unemployment 6.2, consumer spending 1.2, insolvency 1.0.
Betas: GDP -0.12, unemployment 0.15, consumer spending -0.05, insolvency 0.35;
airline index 0.20 per 10 points below 100. First 4 quarters averaged.
"""

from decimal import Decimal as D

import pytest

from engine.commitments import CapitalOffer, commitment_ecl
from engine.params import ParameterSet
from engine.scenarios import MacroPaths, PdShifter
from tests.golden.conftest import make_params


def q(gdp: str, unemp: str, cons: str, insolv: str, airline: str = "100") -> dict[str, D]:
    return {
        "gdp_growth": D(gdp),
        "unemployment": D(unemp),
        "consumer_spending": D(cons),
        "insolvency_rate": D(insolv),
        "airline_index": D(airline),
        "travel_index": D(100),
        "retail_index": D(100),
    }


LONG_RUN = q("1.3", "6.2", "1.2", "1.0")
WILD = q("-50", "50", "-50", "50", "0")  # 5th quarter: outside the averaging window
MACRO = MacroPaths(
    {
        ("base", "emea"): [LONG_RUN] * 4 + [WILD],
        ("upside", "emea"): [q("2.1", "5.7", "2.1", "0.85")] * 4,
        # downside GDP varies by quarter; mean -0.7 (deviation -2.0)
        ("downside", "emea"): [
            q("-0.2", "7.7", "-1.0", "1.5", "85"),
            q("-0.7", "7.7", "-1.0", "1.5", "85"),
            q("-1.2", "7.7", "-1.0", "1.5", "85"),
            q("-0.7", "7.7", "-1.0", "1.5", "85"),
            WILD,
        ],
        ("severe", "emea"): [q("-2.7", "9.2", "-2.8", "2.0")] * 4,
    }
)


@pytest.fixture
def shifter(params: ParameterSet) -> PdShifter:
    return PdShifter(params, MACRO)


def test_logit_shifts(shifter: PdShifter) -> None:
    """downside: -0.12 x -2.0 + 0.15 x 1.5 - 0.05 x -2.2 + 0.35 x 0.5 = 0.750
    severe:   -0.12 x -4.0 + 0.15 x 3.0 - 0.05 x -4.0 + 0.35 x 1.0 = 1.480
    upside:   -0.12 x 0.8 + 0.15 x -0.5 - 0.05 x 0.9 + 0.35 x -0.15 = -0.2685
    airline (downside): + 0.20 x (100 - 85) / 10 = +0.30 -> 1.050"""
    assert shifter.shift("emea", "retail", "base") == 0
    assert shifter.shift("emea", "retail", "downside") == D("0.750")
    assert shifter.shift("emea", "retail", "severe") == D("1.480")
    assert shifter.shift("emea", "retail", "upside") == D("-0.2685")
    assert shifter.shift("emea", "travel_airlines", "downside") == D("1.050")
    assert shifter.shift("north_america", "retail", "severe") == 0  # no path: no shift


def test_scenario_pd(shifter: PdShifter) -> None:
    """logit(1%) + 0.75 -> 2.0936%; airline logit(1%) + 1.05 -> 2.8055%."""
    assert round(shifter.pd(D("0.01"), "emea", "retail")["downside"], 8) == D("0.02093614")
    assert round(shifter.pd(D("0.01"), "emea", "travel_airlines")["downside"], 8) == D("0.02805534")
    assert shifter.pd(D(1), "emea", "retail")["severe"] == 1


def _offer_ecl(p: ParameterSet) -> int:
    offer = CapitalOffer(1, 1, 4_000_000, D("0.30"), 6, False, "active", None, "emea", "retail")
    (r,) = commitment_ecl([offer], p, PdShifter(p, MACRO))
    return r.result.ecl_cents


def test_probability_weighted_ecl() -> None:
    """Grade 6 offer, EAD 12,000. PDs: base 0.8%, upside 0.61277%, downside 1.67860%,
    severe 3.42149%. LGD 70% base/upside, 80% downside/severe.
    0.5 x 0.008 x 0.7 x 12,000 + 0.15 x 0.0061277 x 0.7 x 12,000
    + 0.3 x 0.0167860 x 0.8 x 12,000 + 0.05 x 0.0342149 x 0.8 x 12,000 = 106.09 EUR"""
    assert _offer_ecl(make_params()) == 10_609


def test_moving_weight_to_severe_raises_ecl() -> None:
    """Weights 40/10/30/20 instead of 50/15/30/5: 146.06 EUR (from 106.09)."""
    heavier = make_params(
        scenario_weights={"base": 0.40, "upside": 0.10, "downside": 0.30, "severe": 0.20}
    )
    assert _offer_ecl(heavier) == 14_606
    assert _offer_ecl(heavier) > _offer_ecl(make_params())


def test_ecl_rises_monotonically_with_severe_weight() -> None:
    ecl = []
    for sev in ("0.05", "0.15", "0.25", "0.35"):
        rest = 1 - D(sev) - D("0.30") - D("0.15")
        ecl.append(
            _offer_ecl(
                make_params(
                    scenario_weights={
                        "base": str(rest),
                        "upside": "0.15",
                        "downside": "0.30",
                        "severe": sev,
                    }
                )
            )
        )
    assert ecl == sorted(ecl) and len(set(ecl)) == 4
