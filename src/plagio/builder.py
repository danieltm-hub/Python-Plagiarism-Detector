"""Builds the structural tree of a Python module with LibCST (decisions D2, D3).

Equivalent of ``DependencyControlFlowWalker`` in the C# version. Instead of a
dictionary keyed by node hash, the nearest structural ancestor is kept on a
stack: a node with a label is pushed when visited and popped when left, and
every labelled node found in between becomes its child.
"""

from __future__ import annotations

import sys
from pathlib import Path

import libcst as cst
from libcst.metadata import MetadataWrapper, PositionProvider

from plagio.labels import Label
from plagio.tree import Node

# Nodes whose label does not depend on context. ``Module``, ``If``,
# ``FunctionDef``, ``ClassDef`` and comprehensions are handled separately.
_DIRECT_LABELS: dict[type[cst.CSTNode], Label] = {
    cst.IfExp: Label.CONDITIONAL,
    cst.Match: Label.CONDITIONAL,
    cst.MatchCase: Label.CASE,
    cst.Else: Label.ELSE,
    cst.For: Label.LOOP,
    cst.While: Label.LOOP,
    cst.Lambda: Label.LAMBDA,
    cst.Try: Label.TRY,
    cst.TryStar: Label.TRY,
    cst.ExceptHandler: Label.EXCEPT,
    cst.ExceptStarHandler: Label.EXCEPT,
    cst.Finally: Label.FINALLY,
    cst.With: Label.WITH,
    cst.Return: Label.RETURN,
    cst.Break: Label.BREAK,
    cst.Continue: Label.CONTINUE,
    cst.Raise: Label.RAISE,
    cst.Yield: Label.YIELD,
}

# Subtrees that never contribute structure.
_IGNORED = (cst.Decorator, cst.Annotation)

_COMPREHENSIONS = (cst.ListComp, cst.SetComp, cst.GeneratorExp, cst.DictComp)


class StructureTreeBuilder(cst.CSTVisitor):
    """Visitor that collects the structural tree of one module."""

    METADATA_DEPENDENCIES = (PositionProvider,)

    def __init__(self) -> None:
        super().__init__()
        self.root: Node | None = None
        # Open structural ancestors; the last one receives new children.
        self._stack: list[Node] = []
        # How many tree nodes each CST node pushed, to pop them on leave.
        self._pushed: dict[int, int] = {}
        # Enclosing class/function definitions, to tell methods from functions.
        self._definitions: list[Label] = []
        # ``If`` nodes that are the ``elif`` of another ``If``.
        self._elifs: set[int] = set()

    # Traversal -----------------------------------------------------------

    def on_visit(self, node: cst.CSTNode) -> bool:
        if isinstance(node, _IGNORED):
            return False
        if isinstance(node, _COMPREHENSIONS):
            self._visit_comprehension(node)
            return False
        if isinstance(node, cst.Module):
            self._open_root(node)
        elif isinstance(node, cst.If):
            self._visit_if(node)
        elif isinstance(node, cst.FunctionDef):
            label = self._function_label()
            self._definitions.append(label)
            self._open(node, label).name = node.name.value
        elif isinstance(node, cst.ClassDef):
            self._definitions.append(Label.CLASS)
            self._open(node, Label.CLASS).name = node.name.value
        else:
            label = _DIRECT_LABELS.get(type(node))
            if label is not None:
                self._open(node, label)
        return True

    def on_leave(self, original_node: cst.CSTNode) -> None:
        for _ in range(self._pushed.pop(id(original_node), 0)):
            self._stack.pop()
        if isinstance(original_node, (cst.FunctionDef, cst.ClassDef)):
            self._definitions.pop()

    # Special cases -------------------------------------------------------

    def _open_root(self, module: cst.Module) -> None:
        end_line = max(1, len(module.code.splitlines()))
        self.root = Node(Label.START, 1, end_line)
        self._stack.append(self.root)

    def _visit_if(self, node: cst.If) -> None:
        # ``elif`` is normalised as ``else: if``, like ``else if`` in C#.
        if id(node) in self._elifs:
            self._open(node, Label.ELSE)
        self._open(node, Label.CONDITIONAL)
        if isinstance(node.orelse, cst.If):
            self._elifs.add(id(node.orelse))

    def _function_label(self) -> Label:
        if not self._definitions:
            return Label.FUNCTION
        if self._definitions[-1] is Label.CLASS:
            return Label.METHOD
        return Label.LOCAL_FUNCTION

    def _visit_comprehension(
        self, node: cst.ListComp | cst.SetComp | cst.GeneratorExp | cst.DictComp
    ) -> None:
        """Visit a comprehension as the equivalent nested loops.

        ``[e for a in A if c for b in B]`` becomes LOOP -> CONDITIONAL -> LOOP,
        and the element ``e`` hangs from the innermost node, where a ``for``
        statement would evaluate it.
        """
        opened = 0
        comp: cst.CompFor | None = node.for_in
        while comp is not None:
            self._push(comp, Label.LOOP)
            opened += 1
            comp.target.visit(self)
            comp.iter.visit(self)
            for comp_if in comp.ifs:
                self._push(comp_if, Label.CONDITIONAL)
                opened += 1
                comp_if.test.visit(self)
            comp = comp.inner_for_in

        if isinstance(node, cst.DictComp):
            node.key.visit(self)
            node.value.visit(self)
        else:
            node.elt.visit(self)

        for _ in range(opened):
            self._stack.pop()

    # Helpers -------------------------------------------------------------

    def _open(self, node: cst.CSTNode, label: Label) -> Node:
        """Push a tree node that is popped when ``node`` is left."""
        child = self._push(node, label)
        self._pushed[id(node)] = self._pushed.get(id(node), 0) + 1
        return child

    def _push(self, node: cst.CSTNode, label: Label) -> Node:
        position = self.get_metadata(PositionProvider, node)
        child = Node(label, position.start.line, position.end.line)
        self._stack[-1].children.append(child)
        self._stack.append(child)
        return child


def parse_source(source: str | bytes) -> MetadataWrapper:
    """Parse a module once, so that several analyses can share its metadata.

    ``bytes`` are decoded as Python does (encoding cookie or BOM, else UTF-8).
    Raises ``libcst.ParserSyntaxError`` if the code cannot be parsed.
    """
    # A module fresh from the parser has no shared nodes, so the deep copy
    # that MetadataWrapper makes by default (8 % of the extraction) is skipped.
    return MetadataWrapper(cst.parse_module(source), unsafe_skip_copy=True)


def build_tree_from(wrapper: MetadataWrapper) -> Node:
    """Return the structural tree of an already parsed module."""
    builder = StructureTreeBuilder()
    wrapper.visit(builder)
    assert builder.root is not None
    return builder.root


def build_tree(source: str | bytes) -> Node:
    """Return the structural tree of a Python module (see ``parse_source``)."""
    return build_tree_from(parse_source(source))


def main(argv: list[str] | None = None) -> int:
    """Development helper: print the tree of each file given."""
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    for path in argv if argv is not None else sys.argv[1:]:
        print(path)
        print(build_tree(Path(path).read_bytes()).render())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
