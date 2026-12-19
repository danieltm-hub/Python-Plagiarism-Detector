"""Data dependency graph of each unit (decision D11).

Nodes are the statements that read or write data, labelled by their kind and
never by variable names. Edges go from the statement that defines a name to
every statement that uses it, as resolved by LibCST's ``ScopeProvider``.
Graphs are keyed like the units of ``units.py``: by the first line of each
outermost function or method, and ``MODULE_KEY`` for the code outside them.
"""

from __future__ import annotations

import hashlib
from collections import Counter
from dataclasses import dataclass, field

import libcst as cst
from libcst.metadata import MetadataWrapper, ParentNodeProvider, PositionProvider, ScopeProvider

MODULE_KEY = 0
WL_ITERATIONS = 2

# Statements, or headers of compound statements, that become nodes. ``Expr``
# is handled apart: it is a call, a bare expression or a docstring.
_LABELS: dict[type[cst.CSTNode], str] = {
    cst.Assign: "ASSIGN",
    cst.AnnAssign: "ASSIGN",
    cst.AugAssign: "AUG_ASSIGN",
    cst.Return: "RETURN",
    cst.Raise: "RAISE",
    cst.Del: "DEL",
    cst.Assert: "ASSERT",
    cst.Param: "PARAM",
    cst.If: "IF",
    cst.While: "WHILE",
    cst.For: "FOR",
    cst.With: "WITH",
    cst.ExceptHandler: "EXCEPT",
    cst.ExceptStarHandler: "EXCEPT",
    cst.Match: "MATCH",
    cst.MatchCase: "CASE",
    cst.FunctionDef: "DEF",
    cst.ClassDef: "CLASS",
}
if hasattr(cst, "TypeAlias"):  # ``type X = ...`` (Python 3.12).
    _LABELS[cst.TypeAlias] = "ASSIGN"

# Statements left out of the graph: they carry no logic of their own.
_IGNORED = (
    cst.Import,
    cst.ImportFrom,
    cst.Pass,
    cst.Global,
    cst.Nonlocal,
    cst.Break,
    cst.Continue,
)

_LITERALS = (cst.SimpleString, cst.ConcatenatedString, cst.FormattedString, cst.Ellipsis)


@dataclass(frozen=True, slots=True)
class DataGraph:
    """Directed graph of data dependencies between the statements of a unit."""

    labels: tuple[str, ...] = ()
    lines: tuple[int, ...] = ()
    edges: tuple[tuple[int, int], ...] = ()
    # Weisfeiler–Lehman features (decision D12) and their total count,
    # computed once per graph.
    features: Counter[str] = field(init=False, compare=False, repr=False)
    total: int = field(init=False, compare=False, repr=False)

    def __post_init__(self) -> None:
        features = _wl_features(self.labels, self.edges)
        object.__setattr__(self, "features", features)
        object.__setattr__(self, "total", features.total())

    def __len__(self) -> int:
        return len(self.labels)


def build_data_graphs(wrapper: MetadataWrapper) -> dict[int, DataGraph]:
    """Data graph of every unit of a parsed module, keyed by unit (see module doc)."""
    return _GraphCollector(wrapper).graphs()


class _GraphCollector:
    def __init__(self, wrapper: MetadataWrapper) -> None:
        self._wrapper = wrapper
        self._parents = wrapper.resolve(ParentNodeProvider)
        self._positions = wrapper.resolve(PositionProvider)
        self._scopes = wrapper.resolve(ScopeProvider)
        self._statement_cache: dict[int, cst.CSTNode | None] = {}
        self._all_statements = self._statements()

    def graphs(self) -> dict[int, DataGraph]:
        # Nodes, in source order, grouped by unit.
        nodes: dict[int, list[cst.CSTNode]] = {}
        unit_of: dict[int, int] = {}
        index_of: dict[int, int] = {}
        for statement in self._all_statements:
            unit = self._unit_of(statement)
            if unit is None:
                continue
            members = nodes.setdefault(unit, [])
            unit_of[id(statement)] = unit
            index_of[id(statement)] = len(members)
            members.append(statement)

        edges: dict[int, set[tuple[int, int]]] = {unit: set() for unit in nodes}
        for source, target in self._dependencies():
            unit = unit_of.get(id(source))
            if unit is None or unit != unit_of.get(id(target)) or source is target:
                continue
            edges[unit].add((index_of[id(source)], index_of[id(target)]))

        return {
            unit: DataGraph(
                labels=tuple(_label(statement) for statement in members),
                lines=tuple(self._positions[statement].start.line for statement in members),
                edges=tuple(sorted(edges[unit])),
            )
            for unit, members in nodes.items()
        }

    def _statements(self) -> list[cst.CSTNode]:
        found: list[cst.CSTNode] = []

        class Collector(cst.CSTVisitor):
            def on_visit(self, node: cst.CSTNode) -> bool:
                if _label(node) is not None:
                    found.append(node)
                return True

        self._wrapper.module.visit(Collector())
        return found

    def _dependencies(self) -> list[tuple[cst.CSTNode, cst.CSTNode]]:
        """Pairs (defining statement, using statement)."""
        pairs: list[tuple[cst.CSTNode, cst.CSTNode]] = []
        seen_scopes: set[int] = set()
        for scope in self._scopes.values():
            if scope is None or id(scope) in seen_scopes:
                continue
            seen_scopes.add(id(scope))
            for assignment in scope.assignments:
                node = getattr(assignment, "node", None)
                definition = self._statement_of(node) if node is not None else None
                if definition is None:
                    continue
                for access in assignment.references:
                    use = self._statement_of(access.node)
                    if use is not None:
                        pairs.append((definition, use))

        # ``x += 1`` reads ``x``, but LibCST records it only as a definition.
        for statement in self._all_statements:
            if isinstance(statement, cst.AugAssign) and isinstance(statement.target, cst.Name):
                scope = self._scopes.get(statement.target)
                if scope is None:
                    continue
                for assignment in scope[statement.target.value]:
                    node = getattr(assignment, "node", None)
                    definition = self._statement_of(node) if node is not None else None
                    if definition is not None:
                        pairs.append((definition, statement))
        return pairs

    def _statement_of(self, node: cst.CSTNode) -> cst.CSTNode | None:
        """The statement (graph node) that contains ``node``, if any."""
        key = id(node)
        if key not in self._statement_cache:
            current: cst.CSTNode | None = node
            while current is not None:
                if isinstance(current, _IGNORED):
                    current = None
                    break
                if _label(current) is not None:
                    break
                current = self._parents.get(current)
            self._statement_cache[key] = current
        return self._statement_cache[key]

    def _unit_of(self, statement: cst.CSTNode) -> int | None:
        """Key of the unit a statement belongs to; ``None`` for unit roots."""
        outermost: cst.FunctionDef | None = None
        parent = self._parents.get(statement)
        while parent is not None:
            if isinstance(parent, cst.FunctionDef):
                outermost = parent
            parent = self._parents.get(parent)
        if outermost is None:
            # A function outside any function is a unit itself, not a node.
            return None if isinstance(statement, cst.FunctionDef) else MODULE_KEY
        return self._positions[outermost].start.line


def _label(node: cst.CSTNode) -> str | None:
    if isinstance(node, cst.Expr):
        value = node.value
        if isinstance(value, _LITERALS):
            return None  # Docstrings, bare strings and ``...``.
        if isinstance(value, cst.Await):
            value = value.expression
        return "CALL" if isinstance(value, cst.Call) else "EXPR"
    return _LABELS.get(type(node))


# Weisfeiler–Lehman -------------------------------------------------------------


def _wl_features(labels: tuple[str, ...], edges: tuple[tuple[int, int], ...]) -> Counter[str]:
    """Multiset of node labels after 0..``WL_ITERATIONS`` relabelling rounds.

    Each round, a node's new label is a stable hash of its label and the
    sorted labels of its predecessors and successors.
    """
    predecessors: list[list[int]] = [[] for _ in labels]
    successors: list[list[int]] = [[] for _ in labels]
    for source, target in edges:
        successors[source].append(target)
        predecessors[target].append(source)

    current = list(labels)
    features = Counter(current)
    for _ in range(WL_ITERATIONS):
        current = [
            _digest(
                current[node]
                + "|"
                + ",".join(sorted(current[p] for p in predecessors[node]))
                + "|"
                + ",".join(sorted(current[s] for s in successors[node]))
            )
            for node in range(len(labels))
        ]
        features.update(current)
    return features


def _digest(text: str) -> str:
    # ``hash()`` is salted per process; BLAKE2 gives the same label everywhere.
    return hashlib.blake2b(text.encode("utf-8"), digest_size=8).hexdigest()
