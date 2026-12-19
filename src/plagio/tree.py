"""Structural tree node."""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass, field

from plagio.labels import Label


@dataclass(eq=False, slots=True)
class Node:
    """A structural node.

    Children are kept in a list in source order: unlike the ``HashSet`` used by
    the C# version, order is part of the structure being compared.

    ``name`` holds the identifier of classes and functions for the report only;
    it never takes part in comparisons.
    """

    label: Label
    start_line: int
    end_line: int
    children: list[Node] = field(default_factory=list)
    name: str | None = None

    def preorder(self) -> Iterator[Node]:
        """Yield this node and its descendants, parents before children."""
        stack = [self]
        while stack:
            node = stack.pop()
            yield node
            stack.extend(reversed(node.children))

    def size(self) -> int:
        """Number of nodes in this subtree, including this one."""
        return sum(1 for _ in self.preorder())

    def to_sexpr(self) -> str:
        """Compact one-line form, e.g. ``START(FUNCTION_NODE(LOOP_NODE))``."""
        if not self.children:
            return self.label.value
        inner = ", ".join(child.to_sexpr() for child in self.children)
        return f"{self.label.value}({inner})"

    def render(self) -> str:
        """Multi-line drawing in the format of ``DependencyNode.PrintTree`` (C#)."""
        lines: list[str] = []
        self._render(lines, indent="", is_last=True)
        return "\n".join(lines)

    def _render(self, lines: list[str], indent: str, is_last: bool) -> None:
        lines.append(f"{indent}{'└── ' if is_last else '├── '}{self.label.value}")
        indent += "    " if is_last else "│   "
        last = len(self.children) - 1
        for i, child in enumerate(self.children):
            child._render(lines, indent, is_last=i == last)
