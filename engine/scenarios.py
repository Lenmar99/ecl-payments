"""Forward-looking PDs: macro satellite model (docs/ecl-concept.md, Methodology step 2).

logit(PD_s) = logit(PD_TTC) + sum_d beta_d x mean_q(X^s_{d,q} - Xbar_d)
                            + beta_sector x mean_q((100 - index^s_q) / 10)

averaged over the first `satellite_horizon_quarters` of each scenario's path, per region.
Without macro paths (or for an unknown region) the shift is zero: PD_s = PD_TTC.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from decimal import Decimal, localcontext

from engine.ecl import PRECISION
from engine.params import ParameterSet, dec

DRIVERS = ("gdp_growth", "unemployment", "consumer_spending", "insolvency_rate")
INDICES = ("airline_index", "travel_index", "retail_index")
ZERO, ONE = Decimal(0), Decimal(1)


@dataclass(frozen=True)
class MacroPaths:
    """(scenario, region) -> quarterly values in path order, each a mapping of driver -> value."""

    paths: Mapping[tuple[str, str], Sequence[Mapping[str, Decimal]]]


def logit(p: Decimal) -> Decimal:
    return (p / (ONE - p)).ln()


def inv_logit(x: Decimal) -> Decimal:
    return ONE / (ONE + (-x).exp())


@dataclass
class PdShifter:
    params: ParameterSet
    macro: MacroPaths | None = None
    _cache: dict[tuple[str, str, str], Decimal] = field(default_factory=dict, repr=False)

    def shift(self, region: str, category: str, scenario: str) -> Decimal:
        """Logit shift for one region, merchant category and scenario."""
        key = (region, category, scenario)
        if key in self._cache:
            return self._cache[key]
        value = ZERO
        path = self.macro.paths.get((scenario, region)) if self.macro else None
        if path:
            n = int(self.params.get("satellite_horizon_quarters"))
            quarters = list(path)[:n]
            betas = self.params.get("satellite_betas")
            xbar = self.params.get("macro_long_run")[region]
            with localcontext() as ctx:
                ctx.prec = PRECISION
                for d in DRIVERS:
                    mean_dev = sum((dec(q[d]) - dec(xbar[d]) for q in quarters), ZERO) / len(
                        quarters
                    )
                    value += dec(betas[d]) * mean_dev
                index = self.params.get("sector_index_map").get(category)
                if index:
                    beta = dec(self.params.get("sector_index_betas")[category])
                    mean_gap = sum(((100 - dec(q[index])) / 10 for q in quarters), ZERO)
                    value += beta * mean_gap / len(quarters)
        self._cache[key] = value
        return value

    def pd(self, pd_base: Decimal, region: str = "", category: str = "") -> dict[str, Decimal]:
        """Scenario PDs for every weighted scenario."""
        weights = self.params.scenario_weights()
        if pd_base in (ZERO, ONE):
            return dict.fromkeys(weights, pd_base)
        out = {}
        with localcontext() as ctx:
            ctx.prec = PRECISION
            base_logit = logit(pd_base)
            for s in weights:
                sh = self.shift(region, category, s)
                out[s] = pd_base if sh == 0 else inv_logit(base_logit + sh)
        return out


def scenario_pds(
    shifter: PdShifter | None, params: ParameterSet, pd_base: Decimal, region: str, category: str
) -> dict[str, Decimal]:
    """Helper for modules: TTC PD in every scenario when no shifter is supplied."""
    if shifter is None:
        return dict.fromkeys(params.scenario_weights(), pd_base)
    return shifter.pd(pd_base, region, category)
