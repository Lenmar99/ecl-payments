"""Sensitivity of ECL to +/-10% PD, LGD and adverse scenario weights (shown on every run).

First-order, from each exposure's stored per-scenario results:
- PD shock:   ECL_s x (1 + shock), capped where PD would exceed 100% (no change at PD = 100%)
- LGD shock:  ECL_s x (1 + shock), capped where LGD would exceed 100%; provision-matrix rows
              store a combined loss rate in the PD column with LGD = 1, so the cap uses that rate
- Weights:    downside and severe weights x (1 + shock), base absorbs the difference
ECL is exactly proportional to LGD, and to PD for single-period exposures; for multi-period
Capital exposures the PD result is a linear approximation.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from decimal import Decimal

from engine.ecl import round_cents

ONE = Decimal(1)


@dataclass(frozen=True)
class ScenarioRow:
    exposure_class: str
    scenario: str
    pd: Decimal
    lgd: Decimal
    ecl_cents: int


@dataclass(frozen=True)
class Sensitivity:
    exposure_class: str
    driver: str  # pd | lgd | adverse_weights
    shock: Decimal  # e.g. +0.10 / -0.10
    ecl_cents: int


def _factor(level: Decimal, shock: Decimal) -> Decimal:
    if shock <= 0:
        return ONE + shock
    if level >= ONE:
        return ONE
    return min(ONE + shock, ONE / level) if level > 0 else ONE + shock


def shifted_weights(weights: Mapping[str, Decimal], shock: Decimal) -> dict[str, Decimal]:
    out = dict(weights)
    moved = Decimal(0)
    for s in ("downside", "severe"):
        new = weights[s] * (ONE + shock)
        moved += new - weights[s]
        out[s] = new
    out["base"] = weights["base"] - moved
    if out["base"] < 0:
        raise ValueError("shock too large for the base weight to absorb")
    return out


def sensitivities(
    rows: Sequence[ScenarioRow], weights: Mapping[str, Decimal], shock: Decimal
) -> list[Sensitivity]:
    acc: dict[tuple[str, str, Decimal], Decimal] = defaultdict(Decimal)
    for sign in (shock, -shock):
        w_shift = shifted_weights(weights, sign)
        for r in rows:
            w = weights[r.scenario]
            base = Decimal(r.ecl_cents)
            loss_rate = r.pd if r.lgd >= ONE else r.lgd
            acc[(r.exposure_class, "pd", sign)] += w * base * _factor(r.pd, sign)
            acc[(r.exposure_class, "lgd", sign)] += w * base * _factor(loss_rate, sign)
            acc[(r.exposure_class, "adverse_weights", sign)] += w_shift[r.scenario] * base
    return [
        Sensitivity(cls, driver, sign, round_cents(v))
        for (cls, driver, sign), v in sorted(
            acc.items(), key=lambda kv: (kv[0][0], kv[0][1], kv[0][2])
        )
    ]
