"""Probability of default: horizon conversion and term structure."""

from __future__ import annotations

from collections.abc import Sequence
from decimal import Decimal

ONE = Decimal(1)


def period_hazard(pd_annual: Decimal, days: int, basis: int) -> Decimal:
    """Default probability over `days`, assuming a constant hazard: 1 - (1 - PD)^(days/basis)."""
    if not ONE >= pd_annual >= 0:
        raise ValueError(f"PD must be in [0, 1]: {pd_annual}")
    if days < 0:
        raise ValueError("days must be non-negative")
    if days == basis or pd_annual in (0, 1):
        return pd_annual if days else Decimal(0)
    return ONE - (ONE - pd_annual) ** (Decimal(days) / Decimal(basis))


def marginal_pds(hazards: Sequence[Decimal]) -> list[Decimal]:
    """S(t-1) x h(t) for each period, where S is survival to the start of the period."""
    out, survival = [], ONE
    for h in hazards:
        if not ONE >= h >= 0:
            raise ValueError(f"hazard must be in [0, 1]: {h}")
        out.append(survival * h)
        survival *= ONE - h
    return out


def cumulative_pd(hazards: Sequence[Decimal]) -> Decimal:
    return sum(marginal_pds(hazards), Decimal(0))
