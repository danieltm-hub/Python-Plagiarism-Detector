"""Similarity between units and between two submissions (decision D4)."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass

from plagio.matching import max_weight_matching
from plagio.ted import tree_edit_distance
from plagio.units import Unit


def unit_similarity(a: Unit, b: Unit) -> float:
    """``1 - TED / max(|a|, |b|)``, floored at 0.

    The edit distance can exceed the size of the larger tree (a chain against
    a star of the same size), so the value is clamped to stay in [0, 1].

    The label of the unit roots is ignored. Whether a unit is a function, a
    method or the code at module level says nothing about its structure, and
    moving code into a class or into ``def main():`` is a common disguise.
    """
    distance = tree_edit_distance(a.tree, b.tree, ignore_root_labels=True)
    return max(0.0, 1.0 - distance / max(a.size, b.size))


@dataclass(frozen=True, slots=True)
class UnitMatch:
    """A unit of A paired with a unit of B."""

    a: Unit
    b: Unit
    similarity: float


@dataclass(frozen=True, slots=True)
class Comparison:
    """Result of comparing two submissions.

    ``similarity`` is symmetric; ``coverage_a`` is the fraction of A, weighted
    by size and similarity, that finds a counterpart in B (and the reverse for
    ``coverage_b``). ``matches`` are sorted from most to least similar.
    """

    similarity: float
    coverage_a: float
    coverage_b: float
    matches: tuple[UnitMatch, ...]


def tree_size(unit: Unit) -> int:
    """Size of a unit for the control criterion: nodes of its structural tree."""
    return unit.size


@dataclass(frozen=True, slots=True)
class IndexedComparison:
    """A ``Comparison`` whose matches are ``(row, column, similarity)`` indices.

    Cheap to send between processes; ``resolve`` turns it into a ``Comparison``.
    """

    similarity: float
    coverage_a: float
    coverage_b: float
    matches: tuple[tuple[int, int, float], ...]

    def resolve(self, units_a: Sequence[Unit], units_b: Sequence[Unit]) -> Comparison:
        return Comparison(
            self.similarity,
            self.coverage_a,
            self.coverage_b,
            tuple(UnitMatch(units_a[i], units_b[j], s) for i, j, s in self.matches),
        )


def compare(
    units_a: Sequence[Unit],
    units_b: Sequence[Unit],
    similarity: Callable[[Unit, Unit], float] = unit_similarity,
    size: Callable[[Unit], int] = tree_size,
) -> Comparison:
    """Pair the units of two submissions and score the pair.

    ``similarity`` and ``size`` define the criterion (D13); by default, the
    structural tree (D4).
    """
    return compare_indexed(units_a, units_b, similarity, size).resolve(units_a, units_b)


def compare_indexed(
    units_a: Sequence[Unit],
    units_b: Sequence[Unit],
    similarity: Callable[[Unit, Unit], float] = unit_similarity,
    size: Callable[[Unit], int] = tree_size,
) -> IndexedComparison:
    """Like ``compare``, with the matches given as indices into the inputs."""
    if not units_a or not units_b:
        return IndexedComparison(0.0, 0.0, 0.0, ())

    sizes_a = [size(unit) for unit in units_a]
    sizes_b = [size(unit) for unit in units_b]
    similarities = [[similarity(a, b) for b in units_b] for a in units_a]
    # Weighting by size makes the matching maximise the symmetric score itself.
    weights = [
        [value * (size_a + size_b) for value, size_b in zip(row, sizes_b, strict=True)]
        for row, size_a in zip(similarities, sizes_a, strict=True)
    ]
    matches = sorted(
        ((row, column, similarities[row][column]) for row, column in max_weight_matching(weights)),
        key=lambda match: match[2],
        reverse=True,
    )

    total_a, total_b = sum(sizes_a), sum(sizes_b)
    if total_a == 0 or total_b == 0:
        return IndexedComparison(0.0, 0.0, 0.0, ())
    return IndexedComparison(
        similarity=sum(s * (sizes_a[i] + sizes_b[j]) for i, j, s in matches) / (total_a + total_b),
        coverage_a=sum(s * sizes_a[i] for i, _, s in matches) / total_a,
        coverage_b=sum(s * sizes_b[j] for _, j, s in matches) / total_b,
        matches=tuple(matches),
    )
