from textwrap import dedent

import pytest
from conftest import tiny

from plagio.builder import build_tree_from, parse_source
from plagio.dataflow import build_data_graphs
from plagio.pipeline import eligible_units, run_plan
from plagio.plan import Cutoff, Plan, Ranking, Stage, default_plan
from plagio.submissions import SourceFile, Submission
from plagio.units import extract_units


def names(result) -> list[str]:
    return [f"{pair.a.name}-{pair.b.name}" for pair in result.pairs]


def test_stages_filter_and_later_criteria_run_only_on_survivors(scripted) -> None:
    calls = scripted(
        **{"datos-wl": {("a", "b"): 0.9, ("a", "c"): 0.6, ("b", "c"): 0.1}},
        control={("a", "b"): 0.4, ("a", "c"): 0.8},
    )
    plan = Plan(
        (
            Stage("datos-wl", cutoff=Cutoff("absoluto", 0.5)),
            Stage("control", cutoff=Cutoff("absoluto", 0.7)),
        ),
        Ranking("control"),
    )

    result = run_plan([tiny("a"), tiny("b"), tiny("c")], plan)

    assert [c for c in calls if c[0] == "control"] == [("control", "a-b"), ("control", "a-c")]
    assert names(result) == ["a-c", "a-b", "b-c"]
    assert [p.stages_passed for p in result.pairs] == [2, 1, 0]
    assert [p.flagged for p in result.pairs] == [True, False, False]
    assert [p.score for p in result.pairs] == [0.8, 0.4, None]
    assert set(result.pairs[2].comparisons) == {"datos-wl"}
    assert [(s.before, s.after, s.threshold) for s in result.stages] == [(3, 2, 0.5), (2, 1, 0.7)]


def test_pairs_left_behind_keep_the_order_of_their_last_stage(scripted) -> None:
    scripted(control={("a", "b"): 0.2, ("a", "c"): 0.3, ("b", "c"): 0.9})
    plan = Plan((Stage("control", cutoff=Cutoff("absoluto", 0.95)),), Ranking("control"))

    result = run_plan([tiny("a"), tiny("b"), tiny("c")], plan)

    assert names(result) == ["b-c", "a-c", "a-b"]
    assert not any(p.flagged for p in result.pairs)


def test_relative_cutoff_uses_the_pairs_of_its_stage(scripted) -> None:
    subs = [tiny(name) for name in "abcde"]
    table = {(a.name, b.name): 0.3 for k, a in enumerate(subs) for b in subs[k + 1 :]}
    table[("a", "b")] = 1.0
    scripted(control=table)

    result = run_plan(subs, default_plan())

    (stage,) = result.stages
    assert stage.statistics is not None
    assert stage.statistics.mean == pytest.approx(0.37)
    assert stage.threshold == pytest.approx(0.79)
    assert (stage.before, stage.after) == (10, 1)
    assert [p.flagged for p in result.pairs] == [True] + [False] * 9


def test_best_cutoff_keeps_the_top_pairs(scripted) -> None:
    scripted(control={("a", "b"): 0.5, ("a", "c"): 0.9, ("b", "c"): 0.7})
    plan = Plan((Stage("control", cutoff=Cutoff("mejores", 2)),), Ranking("control"))

    result = run_plan([tiny("a"), tiny("b"), tiny("c")], plan)

    assert names(result) == ["a-c", "b-c", "a-b"]
    assert [p.flagged for p in result.pairs] == [True, True, False]
    assert result.stages[0].threshold == 0.7


def test_without_cutoffs_nothing_is_flagged(scripted) -> None:
    scripted(control={("a", "b"): 0.5, ("a", "c"): 0.9})
    plan = Plan((Stage("control"),), Ranking("control"))

    result = run_plan([tiny("a"), tiny("b"), tiny("c")], plan)

    assert names(result) == ["a-c", "a-b", "b-c"]
    assert not any(p.flagged for p in result.pairs)
    assert all(p.stages_passed == 1 for p in result.pairs)


def test_weighted_ranking(scripted) -> None:
    scripted(
        control={("a", "b"): 1.0, ("a", "c"): 0.2, ("b", "c"): 0.6},
        **{"datos-ged": {("a", "b"): 0.0, ("a", "c"): 1.0, ("b", "c"): 0.6}},
    )
    plan = Plan((), Ranking("ponderado", weights={"control": 1.0, "datos-ged": 3.0}))

    result = run_plan([tiny("a"), tiny("b"), tiny("c")], plan)

    assert names(result) == ["a-c", "b-c", "a-b"]
    assert [p.score for p in result.pairs] == pytest.approx([0.8, 0.6, 0.25])


def test_coverage_metric_takes_the_larger_side() -> None:
    small = dedent(
        """\
        def find(items, key):
            for i, item in enumerate(items):
                if item == key:
                    return i
            return -1
        """
    )
    other = dedent(
        """\
        def parse(text):
            try:
                with open(text) as handle:
                    return handle.read()
            except OSError:
                raise
        """
    )
    plan = Plan((Stage("control", "cobertura"),), Ranking("control", "cobertura"))

    result = run_plan([submission("a", small), submission("b", small + "\n" + other)], plan)

    (pair,) = result.pairs
    comparison = pair.comparisons["control"]
    assert comparison.coverage_a == 1.0
    assert comparison.coverage_b < 1.0
    assert pair.score == 1.0


def submission(name: str, code: str) -> Submission:
    parsed = parse_source(code)
    units = extract_units(build_tree_from(parsed), "main.py", 1, build_data_graphs(parsed))
    return Submission(name, (SourceFile("main.py", code),), tuple(units))


def test_minimum_size_uses_the_measure_of_each_criterion() -> None:
    code = "def f(xs):\n    a = 1\n    b = 2\n    c = a + b\n    return c\n"
    sub = submission("a", code)
    module, unit = sub.units

    assert len(module.graph) == 0
    assert unit.size == 2  # FUNCTION and RETURN.
    assert len(unit.graph) == 5  # PARAM, three assignments and RETURN.
    assert eligible_units(sub, "control", 3) == []
    assert eligible_units(sub, "datos-wl", 3) == [unit]


def test_progress_is_reported_per_criterion(scripted) -> None:
    scripted(**{"datos-wl": {("a", "b"): 1.0}}, control={})
    seen = []
    plan = Plan(
        (Stage("datos-wl", cutoff=Cutoff("absoluto", 0.5)), Stage("control")), Ranking("control")
    )

    run_plan([tiny("a"), tiny("b"), tiny("c")], plan, lambda *args: seen.append(args))

    assert seen == [
        ("Datos (Weisfeiler–Lehman)", 1, 3),
        ("Datos (Weisfeiler–Lehman)", 2, 3),
        ("Datos (Weisfeiler–Lehman)", 3, 3),
        ("Flujo de control", 1, 1),
    ]


def test_fewer_than_two_submissions() -> None:
    result = run_plan([tiny("a")], default_plan())

    assert result.pairs == ()
    assert result.stages[0].before == 0


VARIANTS = [
    "def f(xs):\n    total = 0\n    for x in xs:\n        total += x\n    return total\n",
    "def g(n):\n    while n > 1:\n        if n % 2:\n            n = 3 * n + 1\n        else:\n"
    "            n //= 2\n    return n\n",
    "def h(path):\n    with open(path) as f:\n        return [line.strip() for line in f]\n",
]


def test_worker_processes_give_the_same_result() -> None:
    subs = [
        submission(f"s{k}", VARIANTS[k % 3] + "\n" + VARIANTS[(k * 2) % 3].replace("def ", "def x"))
        for k in range(9)
    ]
    plan = Plan(
        (Stage("datos-wl", cutoff=Cutoff("relativo", 0)), Stage("datos-ged")),
        Ranking("ponderado", weights={"control": 1, "datos-ged": 1}),
        min_size=2,
    )

    alone = run_plan(subs, plan)
    together = run_plan(subs, plan, workers=2)

    assert len(alone.pairs) == 36
    assert [(p.a.name, p.b.name, p.score) for p in alone.pairs] == [
        (p.a.name, p.b.name, p.score) for p in together.pairs
    ]
    first, second = alone.pairs[0], together.pairs[0]
    assert first.comparisons["datos-ged"] == second.comparisons["datos-ged"]
