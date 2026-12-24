"""Similarities between data graphs (decision D12).

- Weisfeiler–Lehman: N. Shervashidze et al., "Weisfeiler-Lehman graph
  kernels", JMLR 12, 2011. Linear in the size of the graphs.
- Approximate graph edit distance: K. Riesen and H. Bunke, "Approximate graph
  edit distance computation by means of bipartite graph matching", Image and
  Vision Computing 27(7), 2009, with the reduced cost matrix of F. Serratosa,
  "Fast computation of bipartite graph matching", Pattern Recognition Letters
  45, 2014. O(n² · m) for graphs of n <= m nodes.
"""

from __future__ import annotations

from plagio.dataflow import DataGraph
from plagio.matching import min_cost_assignment

# Distances kept per process, emptied when full. Small graphs repeat a lot
# (short functions look alike): about half the comparisons of a class are
# found here.
_CACHE_SIZE = 1 << 16
_cache: dict[tuple[object, ...], int] = {}


def wl_similarity(a: DataGraph, b: DataGraph) -> float:
    """``Σ min / Σ max`` over the Weisfeiler–Lehman label counts, in [0, 1]."""
    small, large = a.features, b.features
    if len(small) > len(large):
        small, large = large, small
    common = sum(min(count, large.get(label, 0)) for label, count in small.items())
    # Σ max = Σ a + Σ b − Σ min.
    union = a.total + b.total - common
    if union == 0:
        return 0.0
    return common / union


def ged_similarity(a: DataGraph, b: DataGraph) -> float:
    """``1 - d / max(|V| + |E|)`` with the approximate edit distance, floored at 0."""
    largest = max(len(a) + len(a.edges), len(b) + len(b.edges))
    if largest == 0:
        return 0.0
    return max(0.0, 1.0 - _cached_distance(a, b) / largest)


def _cached_distance(a: DataGraph, b: DataGraph) -> int:
    # The distance depends on labels and edges, not on the lines.
    key = (a.labels, a.edges, b.labels, b.edges)
    distance = _cache.get(key)
    if distance is None:
        if len(_cache) >= _CACHE_SIZE:
            _cache.clear()
        distance = _cache[key] = approximate_edit_distance(a, b)
    return distance


def approximate_edit_distance(a: DataGraph, b: DataGraph) -> int:
    """Upper bound of the edit distance between two graphs (unit costs).

    Nodes are assigned with the Hungarian algorithm (``assign_nodes``); the
    result is the exact cost of editing ``a`` into ``b`` under that
    assignment. Identical graphs are at distance 0, which the assignment
    alone could miss when several nodes look the same.
    """
    if a.labels == b.labels and a.edges == b.edges:
        return 0
    if len(a) == 0 or len(b) == 0:
        return len(a) + len(a.edges) + len(b) + len(b.edges)
    return induced_edit_cost(a, b, assign_nodes(a, b))


def assign_nodes(a: DataGraph, b: DataGraph) -> dict[int, int]:
    """Node of ``b`` for each node of ``a`` kept, minimising the estimated cost.

    Substituting node ``i`` by ``j`` is estimated as the label change plus
    half the difference of in- and out-degrees; deleting or inserting a node,
    as 1 plus half its edges. A substitution never costs more than deleting
    one node and inserting the other, so an optimal assignment substitutes as
    many nodes as the smaller graph has (Riesen–Bunke's (n+m)² matrix would
    find the same cost). The n × m matrix charges each substitution minus the
    deletion or insertion it saves in the larger graph.
    """
    if len(a) > len(b):
        return {i: j for j, i in _assign_smaller(b, a).items()}
    return _assign_smaller(a, b)


def _assign_smaller(small: DataGraph, large: DataGraph) -> dict[int, int]:
    """``assign_nodes`` when ``small`` has no more nodes than ``large``."""
    in_small, out_small = _degrees(small)
    in_large, out_large = _degrees(large)
    labels_large = large.labels
    columns = range(len(large))
    saved = [1 + (in_large[j] + out_large[j]) / 2 for j in columns]
    cost = [
        [
            (label != labels_large[j])
            + (abs(incoming - in_large[j]) + abs(outgoing - out_large[j])) / 2
            - saved[j]
            for j in columns
        ]
        for label, incoming, outgoing in zip(small.labels, in_small, out_small, strict=True)
    ]
    return dict(enumerate(min_cost_assignment(cost)))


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
