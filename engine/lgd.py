"""Loss given default: base or downturn by scenario."""

from __future__ import annotations

from decimal import Decimal

from engine.params import ParameterSet

CENTRAL_BANK = "central_bank"
BANK = "bank_senior_unsecured"
TRADE = "trade_receivables"


def scenario_lgd(params: ParameterSet, key: str, scenario: str) -> Decimal:
    """Downturn LGD in the scenarios listed in downturn_lgd_scenarios, base otherwise."""
    return params.lgd(key, scenario)


def fi_lgd_key(fi_type: str) -> str:
    return CENTRAL_BANK if fi_type == "central_bank" else BANK
