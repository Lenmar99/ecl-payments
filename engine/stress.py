"""Stress tests (docs/ecl-concept.md, Stress lab): single-name failure, sector shock,
correlated downturn, and loss against capital.

- Single-name failure: every exposure to the named merchants defaults now (PD = 100%):
  stressed ECL = sum_s w_s x LGD_s x EAD.
- Sector shock: the sector index falls by N points in every scenario path; the macro
  satellite raises PDs of merchants mapped to that index.
- Correlated downturn: all scenario weight on the severe scenario (downturn LGD, stressed
  pre-default volumes), optionally with sector shocks.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from decimal import Decimal

from engine.ecl import round_cents
from engine.scenarios import MacroPaths


@dataclass(frozen=True)
class ScenarioExposure:
    """One exposure's stored per-scenario LGD and EAD (from run results)."""

    exposure_class: str
    exposure_id: int
    lgd: Mapping[str, Decimal]
    ead_cents: int
    ecl_cents: int  # current probability-weighted ECL


def defaulted_ecl(e: ScenarioExposure, weights: Mapping[str, Decimal]) -> int:
    """ECL if the exposure defaults now: sum_s w_s x LGD_s x EAD."""
    return round_cents(sum((weights[s] * e.lgd[s] * e.ead_cents for s in weights), Decimal(0)))


def shock_sector(macro: MacroPaths, index: str, points: Decimal) -> MacroPaths:
    """Lower one sector index by `points` in every quarter of every scenario."""
    return MacroPaths(
        {
            key: [{**q, index: Decimal(q[index]) - points} for q in path]
            for key, path in macro.paths.items()
        }
    )


@dataclass(frozen=True)
class StressLine:
    exposure_class: str
    base_cents: int
    stressed_cents: int

    @property
    def increase_cents(self) -> int:
        return self.stressed_cents - self.base_cents


def loss_against_capital(lines: Sequence[StressLine], own_funds_cents: int) -> Decimal:
    """Additional loss under stress as a share of own funds."""
    extra = sum(ln.increase_cents for ln in lines)
    return Decimal(extra) / Decimal(own_funds_cents)
