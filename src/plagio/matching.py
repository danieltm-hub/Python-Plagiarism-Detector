"""Optimal assignment with the Hungarian algorithm (decision D6).

Used to pair the units of two submissions so that the total weight (similarity
weighted by size) is as large as possible, with each unit used at most once.
A greedy choice is not enough: with weights ``[[0.9, 0.8], [0.8, 0.1]]`` it
takes 0.9 + 0.1 = 1.0, while the best assignment gives 0.8 + 0.8 = 1.6.

Implementation: shortest augmenting paths with potentials, O(n² · m) for an
n × m matrix with n <= m (Kuhn–Munkres, in the form popularised by e-maxx).
"""

from __future__ import annotations

from collections.abc import Sequence


def max_weight_matching(weights: Sequence[Sequence[float]]) -> list[tuple[int, int]]:
    """Pairs ``(row, column)`` with the largest total weight.

    Each row and each column appears at most once. Pairs whose weight is not
    positive are left out, since they add nothing to the total. The result is
    sorted by row.
    """
    if not weights or not weights[0]:
        return []
    transposed = len(weights) > len(weights[0])
    matrix = [list(column) for column in zip(*weights, strict=True)] if transposed else weights
    highest = max(max(row) for row in matrix)
    cost = [[highest - weight for weight in row] for row in matrix]

    pairs = [
        (row, column)
        for row, column in enumerate(min_cost_assignment(cost))
        if matrix[row][column] > 0
    ]
    if transposed:
        pairs = sorted((column, row) for row, column in pairs)
    return pairs


def min_cost_assignment(cost: Sequence[Sequence[float]]) -> list[int]:
    """Column assigned to each row minimising the total cost (rows <= columns).

    Forbidden pairs should get a large finite cost: infinities would turn the
    potentials into NaN.
    """
    rows, columns = len(cost), len(cost[0])
    infinity = float("inf")
    # Potentials and assignment use 1-based indices; index 0 is a sentinel.
    u = [0.0] * (rows + 1)
    v = [0.0] * (columns + 1)
    row_of_column = [0] * (columns + 1)
    previous = [0] * (columns + 1)

    for row in range(1, rows + 1):
        row_of_column[0] = row
        column = 0
        min_reduced = [infinity] * (columns + 1)
        used = [False] * (columns + 1)
        # Grow a tree of alternating paths until a free column is reached.
        while row_of_column[column] != 0:
            used[column] = True
            current_row = row_of_column[column]
            delta = infinity
            next_column = 0
            for candidate in range(1, columns + 1):
                if used[candidate]:
                    continue
                reduced = cost[current_row - 1][candidate - 1] - u[current_row] - v[candidate]
                if reduced < min_reduced[candidate]:
                    min_reduced[candidate] = reduced
                    previous[candidate] = column
                if min_reduced[candidate] < delta:
                    delta = min_reduced[candidate]
                    next_column = candidate
            for candidate in range(columns + 1):
                if used[candidate]:
                    u[row_of_column[candidate]] += delta
                    v[candidate] -= delta
                else:
                    min_reduced[candidate] -= delta
            column = next_column
        # Flip the augmenting path.
        while column != 0:
            prior = previous[column]
            row_of_column[column] = row_of_column[prior]
            column = prior

    assignment = [0] * rows
    for column in range(1, columns + 1):
        if row_of_column[column] != 0:
            assignment[row_of_column[column] - 1] = column - 1
    return assignment
