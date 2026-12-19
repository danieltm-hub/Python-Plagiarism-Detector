"""Comparing every pair of submissions and flagging the outliers (decision D7)."""

from __future__ import annotations

import math
import statistics
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass
from itertools import combinations

from plagio.similarity import Comparison, compare
from plagio.submissions import Submission

DEFAULT_SIGMAS = 2.0


@dataclass(frozen=True, slots=True)
class PairResult:
    """Comparison of two submissions; ``a`` comes before ``b`` in the input order."""

    a: Submission
    b: Submission
    comparison: Comparison


def compare_all(
    submissions: Sequence[Submission],
    progress: Callable[[int, int], None] | None = None,
) -> list[PairResult]:
    """Compare every pair of submissions, calling ``progress(done, total)`` after each."""
    pairs = list(combinations(submissions, 2))
    results: list[PairResult] = []
    for done, (a, b) in enumerate(pairs, start=1):
        results.append(PairResult(a, b, compare(a.units, b.units)))
        if progress is not None:
            progress(done, len(pairs))
    return results


@dataclass(frozen=True, slots=True)
class Threshold:
    """``mean + sigmas · std`` of a set of scores; values above it are outliers."""

    mean: float
    std: float
    sigmas: float
    count: int

    @property
    def value(self) -> float:
        return self.mean + self.sigmas * self.std

    @property
    def reachable(self) -> bool:
        """Whether any value can exceed the threshold at all.

        Among ``n`` values, the farthest from the mean lies at most
        ``(n - 1) / sqrt(n)`` population standard deviations away, so with
        few values (fewer than 6 for 2σ) nothing can be flagged.
        """
        return self.count > 1 and (self.count - 1) / math.sqrt(self.count) > self.sigmas

    def exceeded_by(self, score: float) -> bool:
        return self.std > 0 and score > self.value


def relative_threshold(scores: Iterable[float], sigmas: float = DEFAULT_SIGMAS) -> Threshold:
    """Threshold over ``scores`` using the population standard deviation."""
    values = list(scores)
    if not values:
        return Threshold(0.0, 0.0, sigmas, 0)
    return Threshold(statistics.fmean(values), statistics.pstdev(values), sigmas, len(values))
