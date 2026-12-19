import random
from functools import cache

import pytest

from plagio.labels import Label
from plagio.ted import tree_edit_distance
from plagio.tree import Node

# Short aliases to write trees compactly.
A, B, C, D, E, F = (
    Label.START,
    Label.LOOP,
    Label.CONDITIONAL,
    Label.RETURN,
    Label.TRY,
    Label.WITH,
)


def t(label: Label, *children: Node) -> Node:
    return Node(label, 1, 1, list(children))


def test_identical_trees_have_distance_zero():
    tree = t(A, t(B, t(C)), t(D))
    assert tree_edit_distance(tree, tree) == 0


def test_rename_costs_one():
    assert tree_edit_distance(t(A), t(B)) == 1


def test_inserting_a_leaf_costs_one():
    assert tree_edit_distance(t(A, t(B)), t(A, t(B), t(C))) == 1


def test_deleting_an_inner_node_lifts_its_children():
    assert tree_edit_distance(t(A, t(B, t(C), t(D))), t(A, t(C), t(D))) == 1


def test_sibling_order_matters():
    assert tree_edit_distance(t(A, t(B), t(C)), t(A, t(C), t(B))) == 2


def test_example_from_the_zhang_shasha_paper():
    # f(d(a, c(b)), e) -> f(c(d(a, b)), e): distance 2.
    f, d, a, c, b, e = A, B, C, D, E, F
    tree_1 = t(f, t(d, t(a), t(c, t(b))), t(e))
    tree_2 = t(f, t(c, t(d, t(a), t(b))), t(e))
    assert tree_edit_distance(tree_1, tree_2) == 2


# Reference implementation: the recursive definition on forests, memoised.
# A forest is a tuple of trees; a tree is (label, forest of children).


def as_forest(node: Node) -> tuple:
    return ((node.label, tuple(as_forest(c)[0] for c in node.children)),)


@cache
def reference_distance(f: tuple, g: tuple) -> int:
    if not f and not g:
        return 0
    if not f:
        return forest_size(g)
    if not g:
        return forest_size(f)
    (label_v, children_v), (label_w, children_w) = f[-1], g[-1]
    return min(
        reference_distance(f[:-1] + children_v, g) + 1,  # delete v
        reference_distance(f, g[:-1] + children_w) + 1,  # insert w
        reference_distance(children_v, children_w)  # map v to w
        + reference_distance(f[:-1], g[:-1])
        + (label_v != label_w),
    )


def forest_size(forest: tuple) -> int:
    return sum(1 + forest_size(children) for _, children in forest)


def random_tree(rng: random.Random, size: int) -> Node:
    labels = [A, B, C, D]
    nodes = [t(rng.choice(labels))]
    for _ in range(size - 1):
        parent = rng.choice(nodes)
        child = t(rng.choice(labels))
        parent.children.insert(rng.randint(0, len(parent.children)), child)
        nodes.append(child)
    return nodes[0]


@pytest.mark.parametrize("seed", range(300))
def test_matches_the_recursive_definition(seed: int):
    rng = random.Random(seed)
    tree_1 = random_tree(rng, rng.randint(1, 7))
    tree_2 = random_tree(rng, rng.randint(1, 7))
    expected = reference_distance(as_forest(tree_1), as_forest(tree_2))
    assert tree_edit_distance(tree_1, tree_2) == expected
    assert tree_edit_distance(tree_2, tree_1) == expected


def test_root_labels_can_be_ignored():
    assert tree_edit_distance(t(A, t(B)), t(C, t(B))) == 1
    assert tree_edit_distance(t(A, t(B)), t(C, t(B)), ignore_root_labels=True) == 0
    # Only the roots: the rest of the tree still counts.
    assert tree_edit_distance(t(A, t(B)), t(C, t(D)), ignore_root_labels=True) == 1


@pytest.mark.parametrize("seed", range(100))
def test_ignoring_root_labels_equals_relabelling_the_root(seed: int):
    rng = random.Random(seed)
    tree_1 = random_tree(rng, rng.randint(1, 7))
    tree_2 = random_tree(rng, rng.randint(1, 7))
    relabelled = Node(tree_2.label, 1, 1, tree_1.children)
    expected = reference_distance(as_forest(relabelled), as_forest(tree_2))
    assert tree_edit_distance(tree_1, tree_2, ignore_root_labels=True) == expected
    assert tree_edit_distance(tree_2, tree_1, ignore_root_labels=True) == expected
