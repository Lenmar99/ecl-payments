"""Model parameter set (one approved version from the model_parameters table)."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any

SCENARIOS = ("base", "upside", "downside", "severe")


def dec(x: Any) -> Decimal:
    """Exact Decimal from a parameter value (via str, so 0.1 stays 0.1)."""
    return x if isinstance(x, Decimal) else Decimal(str(x))


@dataclass(frozen=True)
class ParameterSet:
    version: str
    values: Mapping[str, Any] = field(repr=False)

    def hash(self) -> str:
        blob = json.dumps({"version": self.version, "values": self.values}, sort_keys=True)
        return hashlib.sha256(blob.encode()).hexdigest()[:16]

    def get(self, name: str) -> Any:
        try:
            return self.values[name]
        except KeyError:
            raise KeyError(
                f"model parameter '{name}' missing from version {self.version}"
            ) from None

    def has(self, name: str) -> bool:
        return name in self.values

    # ---- typed accessors

    def scenario_weights(self) -> dict[str, Decimal]:
        w = {s: dec(v) for s, v in self.get("scenario_weights").items()}
        if any(v < 0 for v in w.values()) or sum(w.values()) != 1:
            raise ValueError(f"scenario weights must be non-negative and sum to 1: {w}")
        return w

    def day_count(self) -> int:
        return int(self.get("day_count_basis"))

    def grade_pd(self, grade: int) -> Decimal:
        for row in self.get("pd_grade_table"):
            if int(row["grade"]) == grade:
                return dec(row["pd_12m"])
        raise KeyError(f"no PD for internal rating {grade}")

    def rating_pd(self, rating: str) -> Decimal:
        table = self.get("fi_rating_pd")
        if rating not in table:
            raise KeyError(f"no PD for external rating {rating}")
        return dec(table[rating])

    def is_downturn(self, scenario: str) -> bool:
        return scenario in self.get("downturn_lgd_scenarios")

    def lgd(self, key: str, scenario: str) -> Decimal:
        row = self.get("lgd")[key]
        return dec(row["downturn" if self.is_downturn(scenario) else "base"])

    def individual_threshold_cents(self, key: str) -> int:
        return int(dec(self.get("individual_assessment")[key]) * 100)
