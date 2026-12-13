"""Core expected credit loss sum (docs/ecl-concept.md, Methodology).

ECL = sum_s w_s sum_t S(t-1) h(t) LGD(t) EAD(t) (1 + r)^-t

Exact Decimal arithmetic in cents; the weighted total is rounded once,
half to even, to whole cents.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from decimal import ROUND_HALF_EVEN, Decimal, localcontext

from engine.pd import cumulative_pd, marginal_pds

PRECISION = 34


def round_cents(amount_cents: Decimal) -> int:
    return int(amount_cents.quantize(Decimal(1), rounding=ROUND_HALF_EVEN))


@dataclass(frozen=True)
class ScenarioPath:
    """Conditional default probability and LGD per period for one scenario."""

    hazards: Sequence[Decimal]
    lgds: Sequence[Decimal]


@dataclass(frozen=True)
class EclInput:
    ead_cents: Sequence[int]  # exposure at default per period
    scenarios: Mapping[str, ScenarioPath]
    weights: Mapping[str, Decimal]
    discount_rate: Decimal = Decimal(0)  # effective interest rate per period
    # explicit discount factor per period (overrides discount_rate), for uneven periods
    discount_factors: Sequence[Decimal] | None = None


@dataclass(frozen=True)
class ScenarioResult:
    pd: Decimal  # cumulative PD over the horizon
    lgd: Decimal  # first-period LGD
    ecl_cents: Decimal  # unrounded


@dataclass(frozen=True)
class EclResult:
    ecl_cents: int  # probability-weighted, rounded to the cent
    weighted_pd: Decimal
    weighted_lgd: Decimal
    scenarios: Mapping[str, ScenarioResult]


def _scenario_loss(path: ScenarioPath, ead: Sequence[int], factors: Sequence[Decimal]) -> Decimal:
    if not (len(path.hazards) == len(path.lgds) == len(ead) == len(factors)):
        raise ValueError("hazards, LGDs, EADs and discount factors need one value per period")
    total = Decimal(0)
    for mpd, lgd, e, df in zip(marginal_pds(path.hazards), path.lgds, ead, factors, strict=True):
        if not Decimal(1) >= lgd >= 0:
            raise ValueError(f"LGD must be in [0, 1]: {lgd}")
        total += mpd * lgd * Decimal(e) * df
    return total


def expected_credit_loss(inp: EclInput) -> EclResult:
    if set(inp.scenarios) != set(inp.weights):
        raise ValueError("every scenario needs exactly one weight")
    if any(w < 0 for w in inp.weights.values()) or sum(inp.weights.values()) != 1:
        raise ValueError("scenario weights must be non-negative and sum to 1")
    if any(e < 0 for e in inp.ead_cents):
        raise ValueError("EAD must be non-negative")
    with localcontext() as ctx:
        ctx.prec = PRECISION
        if inp.discount_factors is not None:
            factors = list(inp.discount_factors)
        else:
            factors = [
                Decimal(1) / (Decimal(1) + inp.discount_rate) ** (t + 1)
                for t in range(len(inp.ead_cents))
            ]
        results = {
            s: ScenarioResult(
                pd=cumulative_pd(path.hazards),
                lgd=path.lgds[0],
                ecl_cents=_scenario_loss(path, inp.ead_cents, factors),
            )
            for s, path in inp.scenarios.items()
        }
        w = inp.weights
        return EclResult(
            ecl_cents=round_cents(
                sum((w[s] * r.ecl_cents for s, r in results.items()), Decimal(0))
            ),
            weighted_pd=sum((w[s] * r.pd for s, r in results.items()), Decimal(0)),
            weighted_lgd=sum((w[s] * r.lgd for s, r in results.items()), Decimal(0)),
            scenarios=results,
        )


def single_period(
    ead_cents: int,
    hazard_by_scenario: Mapping[str, Decimal],
    lgd_by_scenario: Mapping[str, Decimal],
    weights: Mapping[str, Decimal],
) -> EclResult:
    """One-period ECL: sum_s w_s x PD_s x LGD_s x EAD (no discounting)."""
    return expected_credit_loss(
        EclInput(
            ead_cents=[ead_cents],
            scenarios={
                s: ScenarioPath([hazard_by_scenario[s]], [lgd_by_scenario[s]]) for s in weights
            },
            weights=weights,
        )
    )


@dataclass(frozen=True)
class ResultRow:
    """One row of run_results: per scenario plus the probability-weighted row."""

    exposure_class: str
    exposure_id: int
    scenario: str
    stage: int | None
    pd: float
    lgd: float
    ead_cents: int
    ecl_cents: int


def result_rows(
    exposure_class: str, exposure_id: int, ead_cents: int, stage: int | None, res: EclResult
) -> list[ResultRow]:
    rows = [
        ResultRow(
            exposure_class,
            exposure_id,
            s,
            stage,
            float(r.pd),
            float(r.lgd),
            ead_cents,
            round_cents(r.ecl_cents),
        )
        for s, r in res.scenarios.items()
    ]
    rows.append(
        ResultRow(
            exposure_class,
            exposure_id,
            "weighted",
            stage,
            float(res.weighted_pd),
            float(res.weighted_lgd),
            ead_cents,
            res.ecl_cents,
        )
    )
    return rows
