"""Tree edit distance with the Zhang–Shasha algorithm (decision D6).

Distance between ordered labelled trees: the minimum number of operations
that turn one tree into the other, where each operation costs 1:

- insert a node,
- delete a node (its children take its place under its parent),
- rename a node (free when both labels are equal).

Reference: K. Zhang and D. Shasha, "Simple fast algorithms for the editing
distance between trees and related problems", SIAM J. Comput. 18(6), 1989.
"""

from __future__ import annotations

from plagio.labels import Label
from plagio.tree import Node


def tree_edit_distance(a: Node, b: Node, *, ignore_root_labels: bool = False) -> int:
    """Return the edit distance between the trees rooted at ``a`` and ``b``.

    With ``ignore_root_labels`` the root of ``a`` takes the label of the root
    of ``b``, so renaming one root into the other is free.
    """
    labels_a, leftmost_a, keyroots_a = _prepare(a)
    labels_b, leftmost_b, keyroots_b = _prepare(b)
    if ignore_root_labels:
        # The root is the last node in postorder.
        labels_a[-1] = labels_b[-1]
    # tree_dist[i][j]: distance between the subtrees rooted at postorder i and j.
    tree_dist = [[0] * len(labels_b) for _ in labels_a]

    for i in keyroots_a:
        for j in keyroots_b:
            _forest_distance(i, j, labels_a, labels_b, leftmost_a, leftmost_b, tree_dist)
    return tree_dist[-1][-1]


def _prepare(root: Node) -> tuple[list[Label], list[int], list[int]]:
    """Postorder labels, leftmost leaf of each node, and the keyroots."""
    labels: list[Label] = []
    leftmost: list[int] = []
    # Iterative postorder. The first postorder index inside a subtree is its
    # leftmost leaf, so it is recorded when the node is first reached.
    stack: list[tuple[Node, bool]] = [(root, False)]
    subtree_start: list[int] = []
    while stack:
        node, children_done = stack.pop()
        if children_done:
            labels.append(node.label)
            leftmost.append(subtree_start.pop())
            continue
        subtree_start.append(len(labels))
        stack.append((node, True))
        stack.extend((child, False) for child in reversed(node.children))

    # A keyroot is the highest postorder index for each distinct leftmost leaf:
    # the root, plus every node that has a left sibling.
    highest: dict[int, int] = {}
    for index, leaf in enumerate(leftmost):
        highest[leaf] = index
    return labels, leftmost, sorted(highest.values())


def _forest_distance(
    i: int,
    j: int,
    labels_a: list[Label],
    labels_b: list[Label],
    leftmost_a: list[int],
    leftmost_b: list[int],
    tree_dist: list[list[int]],
) -> None:
    """Fill ``tree_dist`` for every pair of subtrees sharing keyroots ``i``, ``j``."""
    li, lj = leftmost_a[i], leftmost_b[j]
    rows, cols = i - li + 2, j - lj + 2
    # forest[x][y]: distance between the postorder forests li..li+x-1 and lj..lj+y-1.
    forest = [[0] * cols for _ in range(rows)]
    for x in range(1, rows):
        forest[x][0] = x
    for y in range(1, cols):
        forest[0][y] = y

    for x in range(1, rows):
        node_a = li + x - 1
        for y in range(1, cols):
            node_b = lj + y - 1
            delete = forest[x - 1][y] + 1
            insert = forest[x][y - 1] + 1
            if leftmost_a[node_a] == li and leftmost_b[node_b] == lj:
                # Both forests are whole trees: compare their roots.
                rename = forest[x - 1][y - 1] + (labels_a[node_a] != labels_b[node_b])
                forest[x][y] = min(delete, insert, rename)
                tree_dist[node_a][node_b] = forest[x][y]
            else:
                before_a = leftmost_a[node_a] - li
                before_b = leftmost_b[node_b] - lj
                replace = forest[before_a][before_b] + tree_dist[node_a][node_b]
                forest[x][y] = min(delete, insert, replace)
