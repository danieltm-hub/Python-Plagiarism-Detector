"""Helpers shared by the tests of plans, the pipeline, the report and summaries."""

from collections.abc import Callable, Mapping
from dataclasses import replace

import pytest

from plagio.criteria import CRITERIA
from plagio.labels import Label
from plagio.submissions import SourceFile, Submission
from plagio.tree import Node
from plagio.units import Unit

Table = Mapping[tuple[str, str], float]


def tiny(name: str) -> Submission:
    """A submission with one unit named after it, for scripted criteria."""
    unit = Unit(name, "main.py", Node(Label.START, 1, 1))
    return Submission(name, (SourceFile("main.py", "x = 1\n"),), (unit,))


@pytest.fixture
def scripted(monkeypatch: pytest.MonkeyPatch) -> Callable[..., list[tuple[str, str]]]:
    """Make criteria read the similarity of each pair of ``tiny`` submissions
    from a table, and record the pairs they compare.

    ``scripted(control={("a", "b"): 0.9}, **{"datos-wl": {...}})``; missing
    pairs score 0. Every unit has size 10.
    """
    calls: list[tuple[str, str]] = []

    def install(**tables: Table) -> list[tuple[str, str]]:
        for key, table in tables.items():

            def similarity(a: Unit, b: Unit, key: str = key, table: Table = table) -> float:
                calls.append((key, f"{a.name}-{b.name}"))
                return table.get((a.name, b.name), table.get((b.name, a.name), 0.0))

            fake = replace(CRITERIA[key], size=lambda unit: 10, similarity=similarity)
            monkeypatch.setitem(CRITERIA, key, fake)
        return calls

    return install
