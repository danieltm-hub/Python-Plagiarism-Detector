from textwrap import dedent

import pytest

from plagio.analysis import compare_all, relative_threshold
from plagio.builder import build_tree
from plagio.submissions import SourceFile, Submission
from plagio.units import extract_units

LOOP = """
    def f(xs):
        for x in xs:
            if x:
                return x
"""


def submission(name: str, code: str) -> Submission:
    text = dedent(code)
    units = extract_units(build_tree(text), "main.py")
    return Submission(name, (SourceFile("main.py", text),), tuple(units))


def test_compare_all_pairs_in_input_order() -> None:
    subs = [submission(name, LOOP) for name in "abc"]
    calls = []

    results = compare_all(subs, lambda done, total: calls.append((done, total)))

    assert [(r.a.name, r.b.name) for r in results] == [("a", "b"), ("a", "c"), ("b", "c")]
    assert all(r.comparison.similarity == 1.0 for r in results)
    assert calls == [(1, 3), (2, 3), (3, 3)]


def test_compare_all_with_fewer_than_two_submissions() -> None:
    assert compare_all([]) == []
    assert compare_all([submission("a", LOOP)]) == []


def test_outlier_exceeds_the_threshold() -> None:
    threshold = relative_threshold([0.3] * 9 + [1.0])

    assert threshold.mean == pytest.approx(0.37)
    assert threshold.std == pytest.approx(0.21)
    assert threshold.value == pytest.approx(0.79)
    assert threshold.reachable
    assert threshold.exceeded_by(1.0)
    assert not threshold.exceeded_by(0.3)


def test_equal_scores_flag_nothing() -> None:
    threshold = relative_threshold([0.6] * 20)

    assert threshold.std == 0
    assert not threshold.exceeded_by(0.6)


def test_few_scores_cannot_be_exceeded() -> None:
    # The most extreme of 5 values is (5 - 1) / sqrt(5) ≈ 1.79σ away.
    threshold = relative_threshold([0, 0, 0, 0, 1])

    assert not threshold.reachable
    assert not threshold.exceeded_by(1)


@pytest.mark.parametrize(("count", "reachable"), [(0, False), (1, False), (5, False), (6, True)])
def test_reachable_needs_six_scores_for_two_sigmas(count: int, reachable: bool) -> None:
    assert relative_threshold([0.5] * count).reachable is reachable


def test_sigmas_are_configurable() -> None:
    scores = [0.3] * 9 + [1.0]

    assert relative_threshold(scores, sigmas=1).value == pytest.approx(0.58)
    assert not relative_threshold(scores, sigmas=3).exceeded_by(1.0)
