"""Similarities between data graphs (decision D12).

- Weisfeiler–Lehman: N. Shervashidze et al., "Weisfeiler-Lehman graph
  kernels", JMLR 12, 2011. Linear in the size of the graphs.
- Approximate graph edit distance: K. Riesen and H. Bunke, "Approximate graph
  edit distance computation by means of bipartite graph matching", Image and
  Vision Computing 27(7), 2009. O((n + m)³) for graphs of n and m nodes.
"""

from __future__ import annotations

from plagio.dataflow import DataGraph
from plagio.matching import min_cost_assignment

# Cost of a forbidden assignment; finite so the Hungarian potentials stay finite.
_FORBIDDEN = 1e9


def wl_similarity(a: DataGraph, b: DataGraph) -> float:
    """``Σ min / Σ max`` over the Weisfeiler–Lehman label counts, in [0, 1]."""
    union = sum((a.features | b.features).values())
    if union == 0:
        return 0.0
    return sum((a.features & b.features).values()) / union


def ged_similarity(a: DataGraph, b: DataGraph) -> float:
    """``1 - d / max(|V| + |E|)`` with the approximate edit distance, floored at 0."""
    largest = max(len(a) + len(a.edges), len(b) + len(b.edges))
    if largest == 0:
        return 0.0
    return max(0.0, 1.0 - approximate_edit_distance(a, b) / largest)


def approximate_edit_distance(a: DataGraph, b: DataGraph) -> int:
    """Upper bound of the edit distance between two graphs (unit costs).

    Nodes are assigned with the Hungarian algorithm over a cost matrix that
    estimates the edge edits around each node from its in- and out-degree;
    the result is the exact cost of editing ``a`` into ``b`` under that
    assignment.
    """
    n, m = len(a), len(b)
    if n == 0 or m == 0:
        return n + len(a.edges) + m + len(b.edges)
    in_a, out_a = _degrees(a)
    in_b, out_b = _degrees(b)

    # Rows: nodes of a, then one "insert" row per node of b. Columns: nodes
    # of b, then one "delete" column per node of a.
    size = n + m
    cost = [[_FORBIDDEN] * size for _ in range(size)]
    for i in range(n):
        for j in range(m):
            edge_estimate = abs(in_a[i] - in_b[j]) + abs(out_a[i] - out_b[j])
            cost[i][j] = (a.labels[i] != b.labels[j]) + edge_estimate / 2
        cost[i][m + i] = 1 + (in_a[i] + out_a[i]) / 2
    for j in range(m):
        cost[n + j][j] = 1 + (in_b[j] + out_b[j]) / 2
        for i in range(n):
            cost[n + j][m + i] = 0.0

    assignment = min_cost_assignment(cost)
    mapping = {i: assignment[i] for i in range(n) if assignment[i] < m}
    return induced_edit_cost(a, b, mapping)


def induced_edit_cost(a: DataGraph, b: DataGraph, mapping: dict[int, int]) -> int:
    """Cost of editing ``a`` into ``b`` when node ``i`` of ``a`` becomes ``mapping[i]``.

    Unmapped nodes of ``a`` are deleted and unmapped nodes of ``b`` inserted;
    an edge is kept only when both its ends are mapped onto an edge of ``b``.
    """
    renamed = sum(a.labels[i] != b.labels[j] for i, j in mapping.items())
    deleted = len(a) - len(mapping)
    inserted = len(b) - len(mapping)
    edges_b = set(b.edges)
    kept = sum(
        1
        for source, target in a.edges
        if source in mapping and target in mapping and (mapping[source], mapping[target]) in edges_b
    )
    return renamed + deleted + inserted + (len(a.edges) - kept) + (len(b.edges) - kept)


def _degrees(graph: DataGraph) -> tuple[list[int], list[int]]:
    incoming = [0] * len(graph)
    outgoing = [0] * len(graph)
    for source, target in graph.edges:
        outgoing[source] += 1
        incoming[target] += 1
    return incoming, outgoing
