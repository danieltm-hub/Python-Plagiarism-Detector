"""Relative threshold: flagging the outliers among a set of scores (decision D7)."""

from __future__ import annotations

import math
import statistics
from collections.abc import Iterable
from dataclasses import dataclass

DEFAULT_SIGMAS = 2.0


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
