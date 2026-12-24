"""Comparison plans: which criteria to compute, how to filter and how to rank (D13).

A plan is written in JSON with Spanish keys, since it is user-facing (the web
page writes it, and people can write it by hand)::

    {
      "etapas": [
        {"criterio": "datos-wl", "metrica": "similitud",
         "corte": {"tipo": "relativo", "valor": 1}},
        {"criterio": "control", "corte": {"tipo": "absoluto", "valor": 0.7}}
      ],
      "orden": {"por": "ponderado", "pesos": {"control": 0.6, "datos-wl": 0.4}},
      "tamano_minimo": 3
    }
"""

from __future__ import annotations

import math
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any

from plagio.analysis import DEFAULT_SIGMAS
from plagio.criteria import CRITERIA
from plagio.units import DEFAULT_MIN_UNIT_SIZE

METRICS = {
    "similitud": "similitud",
    "cobertura": "cobertura (la mayor de las dos)",
}
CUTOFFS = ("ninguno", "absoluto", "relativo", "mejores")
WEIGHTED = "ponderado"


class PlanError(ValueError):
    """A plan that cannot be used; the message is meant for the user."""


@dataclass(frozen=True, slots=True)
class Cutoff:
    """Which pairs go on to the next stage, judged by the stage's metric."""

    kind: str = "ninguno"
    value: float = 0.0

    def describe(self) -> str:
        if self.kind == "absoluto":
            return f"≥ {self.value * 100:g} %"
        if self.kind == "relativo":
            return f"> media + {self.value:g}σ" if self.value else "> media"
        if self.kind == "mejores":
            return f"las {self.value:g} mejores"
        return "sin corte"


@dataclass(frozen=True, slots=True)
class Stage:
    criterion: str
    metric: str = "similitud"
    cutoff: Cutoff = Cutoff()


@dataclass(frozen=True, slots=True)
class Ranking:
    """Final order: a criterion's metric, or a weighted mean of several."""

    by: str
    metric: str = "similitud"
    weights: Mapping[str, float] = field(default_factory=dict)

    def criteria(self) -> list[str]:
        return list(self.weights) if self.by == WEIGHTED else [self.by]


@dataclass(frozen=True, slots=True)
class Plan:
    stages: tuple[Stage, ...]
    ranking: Ranking
    min_size: int = DEFAULT_MIN_UNIT_SIZE

    @property
    def filters(self) -> bool:
        """Whether any stage actually filters, so that survivors stand out."""
        return any(stage.cutoff.kind != "ninguno" for stage in self.stages)

    def criteria(self) -> list[str]:
        """Every criterion the plan may compute, in order of first use."""
        keys = [stage.criterion for stage in self.stages] + self.ranking.criteria()
        return list(dict.fromkeys(keys))


def default_plan(sigmas: float = DEFAULT_SIGMAS, min_size: int = DEFAULT_MIN_UNIT_SIZE) -> Plan:
    """One control stage with the relative cutoff of D7: the original behaviour."""
    return Plan(
        stages=(Stage("control", "similitud", Cutoff("relativo", sigmas)),),
        ranking=Ranking("control"),
        min_size=min_size,
    )


# A relative cutoff is computed over the pairs that reach its stage: fine for
# the first one, which sees every pair, but later stages see a few pairs biased
# upwards, where mean + 2σ may be unreachable. So the presets filter first with
# the cheap Weisfeiler–Lehman above its mean (its scale is compressed: unrelated
# code scores about 0.1, a renamed copy 0.75), and then with absolute cutoffs.
PRESETS: dict[str, Plan] = {
    "control": default_plan(),
    "datos-control": Plan(
        stages=(
            Stage("datos-wl", "similitud", Cutoff("relativo", 0.0)),
            Stage("control", "similitud", Cutoff("absoluto", 0.7)),
        ),
        ranking=Ranking("control"),
    ),
    "datos": Plan(
        stages=(
            Stage("datos-wl", "similitud", Cutoff("relativo", 0.0)),
            Stage("datos-ged", "similitud", Cutoff("absoluto", 0.7)),
        ),
        ranking=Ranking("datos-ged"),
    ),
    "completo": Plan(
        stages=(
            Stage("datos-wl", "similitud", Cutoff("relativo", 0.0)),
            Stage("datos-ged", "similitud", Cutoff("absoluto", 0.6)),
            Stage("control", "similitud", Cutoff("absoluto", 0.6)),
        ),
        ranking=Ranking(WEIGHTED, weights={"control": 0.5, "datos-ged": 0.5}),
    ),
}


# JSON ----------------------------------------------------------------------------


def parse_plan(data: Any) -> Plan:
    """Build a plan from its JSON form, or raise ``PlanError`` saying what is wrong."""
    if not isinstance(data, Mapping):
        raise PlanError("el plan debe ser un objeto JSON")
    _only_keys(data, {"etapas", "orden", "tamano_minimo", "preset"}, "el plan")
    if "preset" in data:
        if set(data) != {"preset"}:
            raise PlanError("un plan con 'preset' no admite otras claves")
        return _preset(data["preset"])

    stages_data = data.get("etapas", [])
    if not isinstance(stages_data, list):
        raise PlanError("'etapas' debe ser una lista")
    stages = tuple(_stage(item, k + 1) for k, item in enumerate(stages_data))

    if "orden" in data:
        ranking = _ranking(data["orden"])
    elif stages:
        ranking = Ranking(stages[-1].criterion, stages[-1].metric)
    else:
        ranking = Ranking("control")

    min_size = data.get("tamano_minimo", DEFAULT_MIN_UNIT_SIZE)
    if isinstance(min_size, bool) or not isinstance(min_size, int) or min_size < 1:
        raise PlanError("'tamano_minimo' debe ser un entero mayor o igual que 1")
    return Plan(stages, ranking, min_size)


def plan_to_json(plan: Plan) -> dict[str, Any]:
    """Inverse of ``parse_plan``."""
    ranking: dict[str, Any] = {"por": plan.ranking.by, "metrica": plan.ranking.metric}
    if plan.ranking.by == WEIGHTED:
        ranking["pesos"] = dict(plan.ranking.weights)
    return {
        "etapas": [
            {
                "criterio": stage.criterion,
                "metrica": stage.metric,
                "corte": _cutoff_to_json(stage.cutoff),
            }
            for stage in plan.stages
        ],
        "orden": ranking,
        "tamano_minimo": plan.min_size,
    }


def _preset(name: Any) -> Plan:
    if name not in PRESETS:
        raise PlanError(f"preset desconocido: {name!r}; válidos: {', '.join(PRESETS)}")
    return PRESETS[name]


def _stage(data: Any, number: int) -> Stage:
    where = f"la etapa {number}"
    if not isinstance(data, Mapping):
        raise PlanError(f"{where} debe ser un objeto")
    _only_keys(data, {"criterio", "metrica", "corte"}, where)
    if "criterio" not in data:
        raise PlanError(f"a {where} le falta 'criterio'")
    return Stage(
        criterion=_criterion(data["criterio"], where),
        metric=_metric(data.get("metrica", "similitud"), where),
        cutoff=_cutoff(data.get("corte", {"tipo": "ninguno"}), where),
    )


def _cutoff(data: Any, where: str) -> Cutoff:
    if not isinstance(data, Mapping):
        raise PlanError(f"el corte de {where} debe ser un objeto")
    _only_keys(data, {"tipo", "valor"}, f"el corte de {where}")
    kind = data.get("tipo", "ninguno")
    if kind not in CUTOFFS:
        raise PlanError(f"tipo de corte desconocido en {where}: {kind!r}; válidos: "
                        f"{', '.join(CUTOFFS)}")  # fmt: skip
    if kind == "ninguno":
        return Cutoff()
    value = data.get("valor")
    if isinstance(value, bool) or not isinstance(value, int | float) or not math.isfinite(value):
        raise PlanError(f"el corte de {where} necesita un 'valor' numérico")
    if kind == "absoluto" and not 0 <= value <= 1:
        raise PlanError(f"el corte absoluto de {where} debe estar entre 0 y 1")
    if kind == "relativo" and value < 0:
        raise PlanError(f"el corte relativo de {where} no puede ser negativo")
    if kind == "mejores" and (value < 1 or value != int(value)):
        raise PlanError(f"el corte 'mejores' de {where} debe ser un entero mayor o igual que 1")
    return Cutoff(kind, float(value))


def _ranking(data: Any) -> Ranking:
    if not isinstance(data, Mapping):
        raise PlanError("'orden' debe ser un objeto")
    _only_keys(data, {"por", "metrica", "pesos"}, "'orden'")
    by = data.get("por")
    metric = _metric(data.get("metrica", "similitud"), "'orden'")
    if by == WEIGHTED:
        weights = data.get("pesos")
        if not isinstance(weights, Mapping) or not weights:
            raise PlanError("el orden ponderado necesita 'pesos' por criterio")
        clean: dict[str, float] = {}
        for key, value in weights.items():
            _criterion(key, "'pesos'")
            if isinstance(value, bool) or not isinstance(value, int | float) or value < 0:
                raise PlanError(f"el peso de {key!r} debe ser un número no negativo")
            if value > 0:
                clean[key] = float(value)
        if not clean:
            raise PlanError("al menos un peso debe ser mayor que 0")
        return Ranking(WEIGHTED, metric, clean)
    if "pesos" in data:
        raise PlanError("'pesos' solo se usa con el orden 'ponderado'")
    return Ranking(_criterion(by, "'orden'"), metric)


def _criterion(key: Any, where: str) -> str:
    if key not in CRITERIA:
        raise PlanError(f"criterio desconocido en {where}: {key!r}; válidos: {', '.join(CRITERIA)}")
    return key


def _metric(key: Any, where: str) -> str:
    if key not in METRICS:
        raise PlanError(f"métrica desconocida en {where}: {key!r}; válidas: {', '.join(METRICS)}")
    return key


def _cutoff_to_json(cutoff: Cutoff) -> dict[str, Any]:
    if cutoff.kind == "ninguno":
        return {"tipo": "ninguno"}
    value: float | int = int(cutoff.value) if cutoff.kind == "mejores" else cutoff.value
    return {"tipo": cutoff.kind, "valor": value}


def _only_keys(data: Mapping[str, Any], allowed: set[str], where: str) -> None:
    unknown = sorted(set(data) - allowed)
    if unknown:
        raise PlanError(f"clave desconocida en {where}: {', '.join(map(repr, unknown))}")
