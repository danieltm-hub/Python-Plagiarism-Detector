from textwrap import dedent, indent

import pytest

from plagio.builder import build_tree
from plagio.labels import Label
from plagio.similarity import compare, unit_similarity
from plagio.ted import tree_edit_distance
from plagio.tree import Node
from plagio.units import MODULE_UNIT_NAME, Unit, extract_units

ORIGINAL = """
    def area(shapes):
        total = 0
        for s in shapes:
            if s.kind == "circle":
                total += 3.14 * s.r ** 2
            else:
                total += s.w * s.h
        return total

    def find(items, key):
        for i, item in enumerate(items):
            if item == key:
                return i
        return -1
"""

# Same program with the functions swapped and every identifier renamed.
DISGUISED = """
    def search(xs, target):
        for idx, x in enumerate(xs):
            if x == target:
                return idx
        return -1

    def compute(figs):
        acc = 0
        for f in figs:
            if f.t == "circle":
                acc = acc + 3.14 * f.r * f.r
            else:
                acc = acc + f.w * f.h
        return acc
"""

UNRELATED = """
    def parse(text):
        try:
            with open(text) as handle:
                return handle.read()
        except OSError:
            raise
"""


def units(code: str) -> list[Unit]:
    return extract_units(build_tree(dedent(code)))


def unit(node: Node) -> Unit:
    return Unit("u", "", node)


def chain(size: int) -> Node:
    node = Node(Label.START, 1, 1)
    for _ in range(size - 1):
        node = Node(Label.START, 1, 1, [node])
    return node


def star(size: int) -> Node:
    return Node(Label.START, 1, 1, [Node(Label.START, 1, 1) for _ in range(size - 1)])


def test_unit_similarity_of_identical_trees_is_one():
    tree = build_tree("def f():\n    for x in xs:\n        pass\n")
    assert unit_similarity(unit(tree), unit(tree)) == 1.0


def test_unit_similarity_is_floored_at_zero():
    # The distance (8) exceeds the size of the larger tree (6).
    assert tree_edit_distance(chain(6), star(6)) == 8
    assert unit_similarity(unit(chain(6)), unit(star(6))) == 0.0


def test_renaming_and_reordering_functions_does_not_hide_a_copy():
    result = compare(units(ORIGINAL), units(DISGUISED))
    assert (result.similarity, result.coverage_a, result.coverage_b) == (1.0, 1.0, 1.0)
    pairs = {(m.a.name, m.b.name) for m in result.matches}
    assert pairs == {("area", "compute"), ("find", "search")}


def test_whole_tree_comparison_would_be_fooled_by_reordering():
    # Why D4 compares function by function.
    whole_a = build_tree(dedent(ORIGINAL))
    whole_b = build_tree(dedent(DISGUISED))
    assert tree_edit_distance(whole_a, whole_b) > 0


def test_partial_copy_shows_in_the_coverage():
    only_find = """
        def find(items, key):
            for i, item in enumerate(items):
                if item == key:
                    return i
            return -1
    """
    result = compare(units(only_find), units(ORIGINAL))
    assert result.coverage_a == 1.0
    assert result.coverage_b == pytest.approx(0.5)
    assert result.similarity == pytest.approx(10 / 15)


def test_unrelated_submissions_score_low():
    result = compare(units(ORIGINAL), units(UNRELATED))
    assert result.similarity < 0.5


def test_comparison_is_symmetric():
    a, b = units(ORIGINAL), units(UNRELATED + DISGUISED)
    forward, backward = compare(a, b), compare(b, a)
    assert forward.similarity == pytest.approx(backward.similarity)
    assert forward.coverage_a == pytest.approx(backward.coverage_b)
    assert forward.coverage_b == pytest.approx(backward.coverage_a)


def test_submission_without_units_scores_zero():
    result = compare([], units(ORIGINAL))
    assert (result.similarity, result.coverage_a, result.coverage_b, result.matches) == (
        0.0,
        0.0,
        0.0,
        (),
    )


def test_matches_are_sorted_by_similarity():
    result = compare(units(ORIGINAL), units(UNRELATED + DISGUISED))
    similarities = [m.similarity for m in result.matches]
    assert similarities == sorted(similarities, reverse=True)


def test_function_moved_into_a_class_is_still_a_copy():
    in_class = "class Tools:\n" + indent(dedent(ORIGINAL), "    ")

    result = compare(units(ORIGINAL), units(in_class))

    assert (result.similarity, result.coverage_a, result.coverage_b) == (1.0, 1.0, 1.0)
    pairs = {(m.a.name, m.b.name) for m in result.matches}
    assert pairs == {("area", "Tools.area"), ("find", "Tools.find")}


def test_script_moved_into_main_is_still_a_copy():
    script = """
        for x in xs:
            if x:
                print(x)
    """
    wrapped = """
        def main():
            for item in xs:
                if item:
                    print(item)

        if __name__ == "__main__":
            main()
    """

    # The guard alone (START -> CONDITIONAL) is under the minimum unit size.
    result = compare(units(script), units(wrapped))

    assert (result.similarity, result.coverage_a, result.coverage_b) == (1.0, 1.0, 1.0)
    (match,) = result.matches
    assert (match.a.name, match.b.name) == (MODULE_UNIT_NAME, "main")
