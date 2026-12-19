"""Similarity between units and between two submissions (decision D4)."""

from __future__ import annotations

from collections.abc import Sequence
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


def compare(units_a: Sequence[Unit], units_b: Sequence[Unit]) -> Comparison:
    """Pair the units of two submissions and score the pair."""
    if not units_a or not units_b:
        return Comparison(0.0, 0.0, 0.0, ())

    similarities = [[unit_similarity(a, b) for b in units_b] for a in units_a]
    # Weighting by size makes the matching maximise the symmetric score itself.
    weights = [
        [similarity * (a.size + b.size) for similarity, b in zip(row, units_b, strict=True)]
        for row, a in zip(similarities, units_a, strict=True)
    ]
    matches = sorted(
        (
            UnitMatch(units_a[row], units_b[column], similarities[row][column])
            for row, column in max_weight_matching(weights)
        ),
        key=lambda match: match.similarity,
        reverse=True,
    )

    size_a = sum(unit.size for unit in units_a)
    size_b = sum(unit.size for unit in units_b)
    return Comparison(
        similarity=sum(m.similarity * (m.a.size + m.b.size) for m in matches) / (size_a + size_b),
        coverage_a=sum(m.similarity * m.a.size for m in matches) / size_a,
        coverage_b=sum(m.similarity * m.b.size for m in matches) / size_b,
        matches=tuple(matches),
    )
