import random
from itertools import combinations, permutations

import pytest

from plagio import graph_distance
from plagio.dataflow import DataGraph
from plagio.graph_distance import (
    approximate_edit_distance,
    assign_nodes,
    ged_similarity,
    induced_edit_cost,
    wl_similarity,
)


def graph(labels: str, *edges: tuple[int, int]) -> DataGraph:
    """``graph("ABC", (0, 1))``: one node per letter."""
    return DataGraph(tuple(labels), tuple(range(1, len(labels) + 1)), tuple(edges))


def exact_edit_distance(a: DataGraph, b: DataGraph) -> int:
    """Brute force over every partial one-to-one mapping (small graphs only)."""
    return min(induced_edit_cost(a, b, mapping) for mapping in partial_mappings(a, b))


def partial_mappings(a: DataGraph, b: DataGraph):
    """Every one-to-one mapping from some nodes of ``a`` to nodes of ``b``."""
    for k in range(min(len(a), len(b)) + 1):
        for sources in combinations(range(len(a)), k):
            for targets in permutations(range(len(b)), k):
                yield dict(zip(sources, targets, strict=True))


def estimated_cost(a: DataGraph, b: DataGraph, mapping: dict[int, int]) -> float:
    """What Riesen–Bunke's assignment minimises: degree-based node costs."""

    def degrees(g: DataGraph) -> list[tuple[int, int]]:
        return [
            (sum(t == v for _, t in g.edges), sum(s == v for s, _ in g.edges))
            for v in range(len(g))
        ]

    da, db = degrees(a), degrees(b)
    used = set(mapping.values())
    return (
        sum(
            (a.labels[i] != b.labels[j]) + (abs(da[i][0] - db[j][0]) + abs(da[i][1] - db[j][1])) / 2
            for i, j in mapping.items()
        )
        + sum(1 + sum(da[i]) / 2 for i in range(len(a)) if i not in mapping)
        + sum(1 + sum(db[j]) / 2 for j in range(len(b)) if j not in used)
    )


def random_graph(rng: random.Random, size: int) -> DataGraph:
    edges = {(s, t) for s in range(size) for t in range(size) if s != t and rng.random() < 0.3}
    return graph("".join(rng.choice("ABC") for _ in range(size)), *sorted(edges))


# Weisfeiler–Lehman ---------------------------------------------------------------


@pytest.mark.parametrize("seed", range(50))
def test_wl_is_the_ratio_of_the_multiset_intersection_and_union(seed: int) -> None:
    rng = random.Random(seed)
    a, b = random_graph(rng, rng.randint(0, 6)), random_graph(rng, rng.randint(0, 6))
    union = (a.features | b.features).total()

    expected = (a.features & b.features).total() / union if union else 0.0

    assert wl_similarity(a, b) == expected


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

    # Measured on 500 such pairs: exact in 58 %, 0.9 edits too many on average.
    # Dense random graphs are a hard case; real data graphs are sparser.
    assert exact >= 50


@pytest.mark.parametrize("seed", range(200))
def test_the_reduced_matrix_finds_an_optimal_assignment(seed: int) -> None:
    rng = random.Random(seed)
    a, b = random_graph(rng, rng.randint(1, 5)), random_graph(rng, rng.randint(1, 5))

    mapping = assign_nodes(a, b)

    # As many substitutions as the smaller graph has nodes, one-to-one...
    assert len(mapping) == len(set(mapping.values())) == min(len(a), len(b))
    # ...and the lowest estimated cost of any partial mapping, as with the
    # (n+m)² matrix of Riesen and Bunke.
    best = min(estimated_cost(a, b, m) for m in partial_mappings(a, b))
    assert estimated_cost(a, b, mapping) == pytest.approx(best)


def test_ged_finds_identical_graphs_wherever_they_are() -> None:
    # Four nodes with the same label and degrees: the assignment alone could
    # pair them crosswise.
    a = graph("AAAA", (0, 1), (2, 3))
    moved = DataGraph(a.labels, (10, 20, 30, 40), a.edges)

    assert approximate_edit_distance(a, moved) == 0
    assert ged_similarity(a, moved) == 1.0


def test_ged_similarity_reuses_the_distance_of_equal_shapes(monkeypatch) -> None:
    calls = []
    distance = graph_distance.approximate_edit_distance
    monkeypatch.setattr(graph_distance, "_cache", {})
    monkeypatch.setattr(
        graph_distance,
        "approximate_edit_distance",
        lambda a, b: calls.append((a, b)) or distance(a, b),
    )
    a, b = graph("AB", (0, 1)), graph("ABC", (0, 1), (1, 2))
    moved = DataGraph(a.labels, (7, 8), a.edges)

    assert ged_similarity(a, b) == ged_similarity(moved, b) == pytest.approx(1 - 2 / 5)
    assert len(calls) == 1


def test_the_distance_cache_is_bounded(monkeypatch) -> None:
    monkeypatch.setattr(graph_distance, "_cache", {})
    monkeypatch.setattr(graph_distance, "_CACHE_SIZE", 2)

    for size in range(1, 6):
        ged_similarity(graph("A" * size), graph("B"))

    assert 1 <= len(graph_distance._cache) <= 2
