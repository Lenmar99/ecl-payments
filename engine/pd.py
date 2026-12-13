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


def reversion_weight(elapsed_days: int, forecast_days: int, reversion_days: int) -> Decimal:
    """Weight on the forecast PD for a period starting `elapsed_days` in (US GAAP reversion):
    1 inside the forecast period, then straight-line to 0 over the reversion period."""
    if elapsed_days < forecast_days:
        return ONE
    if reversion_days <= 0:
        return Decimal(0)
    return max(Decimal(0), ONE - Decimal(elapsed_days - forecast_days) / Decimal(reversion_days))


def reverted_annual_pd(
    pd_forecast: Decimal,
    pd_long_run: Decimal,
    elapsed_days: int,
    forecast_days: int,
    reversion_days: int,
) -> Decimal:
    """Annual PD for a period: w x forecast PD + (1 - w) x long-run PD."""
    w = reversion_weight(elapsed_days, forecast_days, reversion_days)
    return w * pd_forecast + (ONE - w) * pd_long_run
