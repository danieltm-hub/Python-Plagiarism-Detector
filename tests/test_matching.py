import itertools
import random

import pytest

from plagio.matching import max_weight_matching, min_cost_assignment


def total(weights: list[list[float]], pairs: list[tuple[int, int]]) -> float:
    return sum(weights[row][column] for row, column in pairs)


def brute_force_best(weights: list[list[float]]) -> float:
    rows, columns = len(weights), len(weights[0])
    if rows <= columns:
        return max(
            sum(weights[r][c] for r, c in enumerate(perm))
            for perm in itertools.permutations(range(columns), rows)
        )
    return max(
        sum(weights[r][c] for c, r in enumerate(perm))
        for perm in itertools.permutations(range(rows), columns)
    )


def assert_valid(pairs: list[tuple[int, int]]) -> None:
    rows = [row for row, _ in pairs]
    columns = [column for _, column in pairs]
    assert len(set(rows)) == len(rows)
    assert len(set(columns)) == len(columns)
    assert rows == sorted(rows)


def test_beats_the_greedy_choice():
    weights = [[0.9, 0.8], [0.8, 0.1]]
    assert max_weight_matching(weights) == [(0, 1), (1, 0)]


def test_empty_inputs():
    assert max_weight_matching([]) == []
    assert max_weight_matching([[]]) == []


def test_pairs_without_weight_are_left_out():
    weights = [[0.0, 0.0], [0.0, 0.7]]
    assert max_weight_matching(weights) == [(1, 1)]


def test_more_rows_than_columns():
    weights = [[0.1], [0.9], [0.5]]
    assert max_weight_matching(weights) == [(1, 0)]


def test_more_columns_than_rows():
    weights = [[0.1, 0.9, 0.5]]
    assert max_weight_matching(weights) == [(0, 1)]


@pytest.mark.parametrize("seed", range(200))
def test_matches_brute_force(seed: int):
    rng = random.Random(seed)
    rows, columns = rng.randint(1, 6), rng.randint(1, 6)
    weights = [[round(rng.random(), 3) for _ in range(columns)] for _ in range(rows)]
    pairs = max_weight_matching(weights)
    assert_valid(pairs)
    assert total(weights, pairs) == pytest.approx(brute_force_best(weights))


@pytest.mark.parametrize("seed", range(100))
def test_min_cost_assignment_with_negative_costs(seed: int):
    # The reduced matrix of the graph edit distance has negative entries.
    rng = random.Random(seed)
    rows = rng.randint(1, 5)
    columns = rng.randint(rows, 6)
    cost = [
        [rng.choice([-2.5, -1, -0.5, 0, 0.5, 1, 3]) for _ in range(columns)] for _ in range(rows)
    ]

    assignment = min_cost_assignment(cost)

    assert len(set(assignment)) == rows
    best = min(
        sum(cost[r][c] for r, c in enumerate(columns_used))
        for columns_used in itertools.permutations(range(columns), rows)
    )
    assert sum(cost[r][c] for r, c in enumerate(assignment)) == pytest.approx(best)
