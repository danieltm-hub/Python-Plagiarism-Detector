"""The comparison criteria that a plan can combine (decision D13).

Each criterion says how to measure a unit (for the minimum size and for the
weights of the matching) and how similar two units are. Criteria are looked
up by key, so that worker processes can rebuild them from a string.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass

from plagio.graph_distance import ged_similarity, wl_similarity
from plagio.similarity import IndexedComparison, compare_indexed, tree_size, unit_similarity
from plagio.units import Unit


@dataclass(frozen=True, slots=True)
class Criterion:
    key: str
    title: str
    description: str
    size: Callable[[Unit], int]
    similarity: Callable[[Unit, Unit], float]

    def compare(self, units_a: Sequence[Unit], units_b: Sequence[Unit]) -> IndexedComparison:
        return compare_indexed(units_a, units_b, self.similarity, self.size)


def _graph_size(unit: Unit) -> int:
    return len(unit.graph)


def _wl(a: Unit, b: Unit) -> float:
    return wl_similarity(a.graph, b.graph)


def _ged(a: Unit, b: Unit) -> float:
    return ged_similarity(a.graph, b.graph)


CONTROL = Criterion(
    "control",
    "Flujo de control",
    "Distancia de edición entre los árboles de estructuras de control (Zhang–Shasha).",
    tree_size,
    unit_similarity,
)
DATA_WL = Criterion(
    "datos-wl",
    "Datos (Weisfeiler–Lehman)",
    "Patrones de dependencia de datos alrededor de cada sentencia. Rápido.",
    _graph_size,
    _wl,
)
DATA_GED = Criterion(
    "datos-ged",
    "Datos (edición aproximada)",
    "Distancia de edición aproximada entre grafos de datos (Riesen–Bunke). Más lento.",
    _graph_size,
    _ged,
)

CRITERIA: dict[str, Criterion] = {c.key: c for c in (CONTROL, DATA_WL, DATA_GED)}
