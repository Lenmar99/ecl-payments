"""Model monitoring statistics (docs/ecl-concept.md, Validation, monitoring and governance).

- Discrimination: AUC (Mann-Whitney) and Gini = 2 x AUC - 1
- Calibration: predicted vs observed default rate per grade; one-sided binomial test and
  Jeffreys test (posterior Beta(d + 1/2, n - d + 1/2)); a grade fails when the observed rate
  is significantly above the prediction at the chosen confidence
- Stability: population stability index, PSI = sum (a - e) x ln(a / e)
- Loss backtest: expected vs realised loss, variance flagged above a threshold
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass

from scipy import stats

EPS = 1e-6  # floor for empty PSI bins


def auc(scores: Sequence[float], defaults: Sequence[bool]) -> float:
    """Probability that a random defaulter scores above a random non-defaulter (ties = 1/2)."""
    if len(scores) != len(defaults):
        raise ValueError("scores and outcomes must have the same length")
    pairs = sorted(zip(scores, defaults, strict=True))
    n_bad = sum(defaults)
    n_good = len(defaults) - n_bad
    if n_bad == 0 or n_good == 0:
        raise ValueError("need at least one default and one non-default")
    # rank-sum with average ranks for ties
    rank_sum, i = 0.0, 0
    while i < len(pairs):
        j = i
        while j < len(pairs) and pairs[j][0] == pairs[i][0]:
            j += 1
        avg_rank = (i + 1 + j) / 2
        rank_sum += avg_rank * sum(1 for k in range(i, j) if pairs[k][1])
        i = j
    return (rank_sum - n_bad * (n_bad + 1) / 2) / (n_bad * n_good)


def gini(scores: Sequence[float], defaults: Sequence[bool]) -> float:
    return 2 * auc(scores, defaults) - 1


@dataclass(frozen=True)
class GradeCalibration:
    grade: str
    n: int
    defaults: int
    predicted_pd: float
    observed_rate: float
    binomial_p: float  # P(X >= d | n, pd)
    jeffreys_p: float  # P(true PD <= predicted | data)

    def fails(self, confidence: float) -> bool:
        alpha = 1 - confidence
        return self.binomial_p < alpha or self.jeffreys_p < alpha


def calibrate_grade(grade: str, n: int, defaults: int, predicted_pd: float) -> GradeCalibration:
    if not 0 <= defaults <= n or n == 0:
        raise ValueError("need 0 <= defaults <= n and n > 0")
    binom_p = float(stats.binom.sf(defaults - 1, n, predicted_pd))
    jeff_p = float(stats.beta.cdf(predicted_pd, defaults + 0.5, n - defaults + 0.5))
    return GradeCalibration(grade, n, defaults, predicted_pd, defaults / n, binom_p, jeff_p)


def psi(expected: Sequence[float], actual: Sequence[float]) -> float:
    """PSI over matching bins of two share vectors (each normalised to sum to 1)."""
    if len(expected) != len(actual) or not expected:
        raise ValueError("bins must match")
    te, ta = sum(expected), sum(actual)
    total = 0.0
    for e, a in zip(expected, actual, strict=True):
        pe, pa = max(e / te, EPS), max(a / ta, EPS)
        total += (pa - pe) * math.log(pa / pe)
    return total


def psi_status(value: float, watch: float, redevelop: float) -> str:
    return "redevelop" if value > redevelop else "watch" if value > watch else "stable"


def bin_shares(values: Sequence[float], edges: Sequence[float]) -> list[float]:
    """Share of values per bin; edges are inner cut points (len(edges) + 1 bins)."""
    counts = [0] * (len(edges) + 1)
    for v in values:
        k = sum(1 for e in edges if v > e)
        counts[k] += 1
    n = max(1, len(values))
    return [c / n for c in counts]


def quantile_edges(values: Sequence[float], bins: int) -> list[float]:
    xs = sorted(values)
    if not xs:
        return []
    edges = [xs[min(len(xs) - 1, int(len(xs) * q / bins))] for q in range(1, bins)]
    return sorted(set(edges))


@dataclass(frozen=True)
class Backtest:
    label: str
    expected: float
    realised: float

    @property
    def variance(self) -> float | None:
        return None if self.expected == 0 else self.realised / self.expected - 1

    def needs_explanation(self, threshold: float) -> bool:
        v = self.variance
        return v is None or abs(v) > threshold
