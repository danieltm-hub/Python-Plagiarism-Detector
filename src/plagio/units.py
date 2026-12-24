"""Splitting a structural tree into comparison units (decision D4).

Units are the outermost ``FUNCTION_NODE`` and ``METHOD_NODE`` subtrees (local
functions, nested classes and lambdas stay inside the unit that contains them),
plus one module unit per file with whatever is left outside them.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field

from plagio.dataflow import MODULE_KEY, DataGraph
from plagio.labels import Label
from plagio.tree import Node

DEFAULT_MIN_UNIT_SIZE = 3
MODULE_UNIT_NAME = "<módulo>"

_UNIT_LABELS = (Label.FUNCTION, Label.METHOD)


@dataclass(frozen=True, slots=True)
class Unit:
    """A piece of a submission compared on its own."""

    name: str
    file: str
    tree: Node
    size: int = field(init=False)
    # Data dependency graph (D11); empty when the unit was built without one.
    graph: DataGraph = field(default_factory=DataGraph, compare=False)

    def __post_init__(self) -> None:
        object.__setattr__(self, "size", self.tree.size())


def extract_units(
    root: Node,
    file: str = "",
    min_size: int = DEFAULT_MIN_UNIT_SIZE,
    graphs: Mapping[int, DataGraph] | None = None,
) -> list[Unit]:
    """Split the tree of one file into units, dropping those under ``min_size`` nodes.

    The module unit comes first, followed by functions and methods in source
    order. Classes left without children in the module unit are dropped, so
    files with the same number of classes do not look alike for that alone.

    ``graphs`` are the data graphs of ``dataflow.build_data_graphs`` for the
    same file; each unit takes the one with its key.
    """
    functions: list[Unit] = []
    module_tree = _without_units(root, [], file, functions)
    units = [Unit(MODULE_UNIT_NAME, file, module_tree), *functions]
    if graphs:
        units = [
            Unit(unit.name, unit.file, unit.tree, graphs.get(_key(unit), DataGraph()))
            for unit in units
        ]
    return [unit for unit in units if unit.size >= min_size]


def _key(unit: Unit) -> int:
    return MODULE_KEY if unit.tree.label is Label.START else unit.tree.start_line


def _without_units(node: Node, scope: list[str], file: str, found: list[Unit]) -> Node:
    """Copy ``node`` leaving out unit subtrees, which are appended to ``found``."""
    copy = Node(node.label, node.start_line, node.end_line, name=node.name)
    for child in node.children:
        if child.label in _UNIT_LABELS:
            name = ".".join([*scope, child.name or "?"])
            found.append(Unit(name, file, child))
        elif child.label is Label.CLASS:
            inner = _without_units(child, [*scope, child.name or "?"], file, found)
            if inner.children:
                copy.children.append(inner)
        else:
            copy.children.append(_without_units(child, scope, file, found))
    return copy
