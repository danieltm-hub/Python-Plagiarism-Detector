import random
from itertools import combinations, permutations

import pytest

from plagio.dataflow import DataGraph
from plagio.graph_distance import (
    approximate_edit_distance,
    ged_similarity,
    induced_edit_cost,
    wl_similarity,
)


def graph(labels: str, *edges: tuple[int, int]) -> DataGraph:
    """``graph("ABC", (0, 1))``: one node per letter."""
    return DataGraph(tuple(labels), tuple(range(1, len(labels) + 1)), tuple(edges))


def exact_edit_distance(a: DataGraph, b: DataGraph) -> int:
    """Brute force over every partial one-to-one mapping (small graphs only)."""
    best = None
    for k in range(min(len(a), len(b)) + 1):
        for sources in combinations(range(len(a)), k):
            for targets in permutations(range(len(b)), k):
                cost = induced_edit_cost(a, b, dict(zip(sources, targets, strict=True)))
                best = cost if best is None else min(best, cost)
    assert best is not None
    return best


def random_graph(rng: random.Random, size: int) -> DataGraph:
    edges = {(s, t) for s in range(size) for t in range(size) if s != t and rng.random() < 0.3}
    return graph("".join(rng.choice("ABC") for _ in range(size)), *sorted(edges))


# Weisfeiler–Lehman ---------------------------------------------------------------


def test_wl_identical_graphs() -> None:
    a = graph("ABC", (0, 1), (1, 2))
    assert wl_similarity(a, a) == 1.0


def test_wl_disjoint_labels() -> None:
    assert wl_similarity(graph("AA"), graph("BB")) == 0.0


def test_wl_empty_graphs() -> None:
    assert wl_similarity(DataGraph(), DataGraph()) == 0.0
    assert wl_similarity(DataGraph(), graph("A")) == 0.0


def test_wl_sees_the_edges() -> None:
    chain = graph("ABC", (0, 1), (1, 2))
    reversed_chain = graph("ABC", (2, 1), (1, 0))
    no_edges = graph("ABC")

    # Same labels, so the first round (3 of 9 labels each) always matches.
    assert wl_similarity(chain, reversed_chain) == pytest.approx(3 / 15)
    assert wl_similarity(chain, no_edges) == pytest.approx(3 / 15)


@pytest.mark.parametrize("seed", range(30))
def test_wl_is_symmetric_and_bounded(seed: int) -> None:
    rng = random.Random(seed)
    a, b = random_graph(rng, rng.randint(1, 6)), random_graph(rng, rng.randint(1, 6))

    assert wl_similarity(a, b) == wl_similarity(b, a)
    assert 0.0 <= wl_similarity(a, b) <= 1.0


# Approximate edit distance --------------------------------------------------------


def test_ged_identical_graphs() -> None:
    a = graph("ABCA", (0, 1), (1, 2), (3, 0))
    assert approximate_edit_distance(a, a) == 0
    assert ged_similarity(a, a) == 1.0


def test_ged_single_edits() -> None:
    base = graph("AB", (0, 1))
    assert approximate_edit_distance(base, graph("AC", (0, 1))) == 1  # Rename.
    assert approximate_edit_distance(base, graph("AB")) == 1  # Delete an edge.
    assert approximate_edit_distance(base, graph("ABC", (0, 1))) == 1  # Insert a node.
    assert approximate_edit_distance(base, graph("ABC", (0, 1), (1, 2))) == 2


def test_ged_against_an_empty_graph() -> None:
    a = graph("AB", (0, 1))
    assert approximate_edit_distance(a, DataGraph()) == 3
    assert approximate_edit_distance(DataGraph(), a) == 3
    assert ged_similarity(a, DataGraph()) == 0.0
    assert ged_similarity(DataGraph(), DataGraph()) == 0.0


@pytest.mark.parametrize("seed", range(150))
def test_ged_is_an_upper_bound_of_the_exact_distance(seed: int) -> None:
    rng = random.Random(seed)
    a, b = random_graph(rng, rng.randint(1, 4)), random_graph(rng, rng.randint(1, 4))

    approx = approximate_edit_distance(a, b)
    exact = exact_edit_distance(a, b)

    assert approx >= exact
    assert approx <= len(a) + len(a.edges) + len(b) + len(b.edges)
    assert 0.0 <= ged_similarity(a, b) <= 1.0


def test_ged_is_usually_exact_on_small_graphs() -> None:
    rng = random.Random(0)
    pairs = [(random_graph(rng, 4), random_graph(rng, 4)) for _ in range(100)]

    exact = sum(approximate_edit_distance(a, b) == exact_edit_distance(a, b) for a, b in pairs)

    # Measured on 500 such pairs: exact in 54 %, one edit too many on average.
    # Dense random graphs are a hard case; real data graphs are sparser.
    assert exact >= 50
