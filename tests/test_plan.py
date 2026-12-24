import re

import pytest

from plagio.plan import (
    PRESETS,
    Cutoff,
    Plan,
    PlanError,
    Ranking,
    Stage,
    default_plan,
    parse_plan,
    plan_to_json,
)


def test_parses_a_full_plan() -> None:
    plan = parse_plan(
        {
            "etapas": [
                {
                    "criterio": "datos-wl",
                    "metrica": "similitud",
                    "corte": {"tipo": "relativo", "valor": 1},
                },
                {"criterio": "control", "corte": {"tipo": "absoluto", "valor": 0.7}},
                {
                    "criterio": "datos-ged",
                    "metrica": "cobertura",
                    "corte": {"tipo": "mejores", "valor": 5},
                },
            ],
            "orden": {"por": "ponderado", "pesos": {"control": 3, "datos-ged": 1, "datos-wl": 0}},
            "tamano_minimo": 4,
        }
    )

    assert plan == Plan(
        stages=(
            Stage("datos-wl", "similitud", Cutoff("relativo", 1.0)),
            Stage("control", "similitud", Cutoff("absoluto", 0.7)),
            Stage("datos-ged", "cobertura", Cutoff("mejores", 5.0)),
        ),
        ranking=Ranking("ponderado", "similitud", {"control": 3.0, "datos-ged": 1.0}),
        min_size=4,
    )
    assert plan.filters
    assert plan.criteria() == ["datos-wl", "control", "datos-ged"]


def test_defaults() -> None:
    plan = parse_plan({"etapas": [{"criterio": "datos-wl", "metrica": "cobertura"}]})

    assert plan.stages == (Stage("datos-wl", "cobertura", Cutoff()),)
    assert plan.ranking == Ranking("datos-wl", "cobertura")
    assert plan.min_size == 3
    assert not plan.filters


def test_no_stages_ranks_by_control() -> None:
    plan = parse_plan({})

    assert plan.stages == ()
    assert plan.ranking == Ranking("control")
    assert plan.criteria() == ["control"]


def test_ranking_criteria_are_computed_too() -> None:
    plan = parse_plan(
        {"etapas": [{"criterio": "datos-wl"}], "orden": {"por": "control", "metrica": "cobertura"}}
    )

    assert plan.criteria() == ["datos-wl", "control"]


def test_default_plan_is_the_relative_threshold_of_d7() -> None:
    assert default_plan(1.5, 6) == Plan(
        (Stage("control", "similitud", Cutoff("relativo", 1.5)),), Ranking("control"), 6
    )
    assert PRESETS["control"] == default_plan()


def test_presets_by_name() -> None:
    assert parse_plan({"preset": "datos-control"}) is PRESETS["datos-control"]


@pytest.mark.parametrize("name", PRESETS)
def test_presets_survive_a_round_trip(name: str) -> None:
    assert parse_plan(plan_to_json(PRESETS[name])) == PRESETS[name]


def test_json_form() -> None:
    plan = Plan(
        (Stage("control", "cobertura", Cutoff("mejores", 3.0)), Stage("datos-wl")),
        Ranking("ponderado", "similitud", {"control": 1.0}),
        5,
    )

    assert plan_to_json(plan) == {
        "etapas": [
            {
                "criterio": "control",
                "metrica": "cobertura",
                "corte": {"tipo": "mejores", "valor": 3},
            },
            {"criterio": "datos-wl", "metrica": "similitud", "corte": {"tipo": "ninguno"}},
        ],
        "orden": {"por": "ponderado", "metrica": "similitud", "pesos": {"control": 1.0}},
        "tamano_minimo": 5,
    }


@pytest.mark.parametrize(
    ("cutoff", "text"),
    [
        (Cutoff(), "sin corte"),
        (Cutoff("absoluto", 0.75), "≥ 75 %"),
        (Cutoff("relativo", 2.0), "> media + 2σ"),
        (Cutoff("relativo", 0.0), "> media"),
        (Cutoff("mejores", 10.0), "las 10 mejores"),
    ],
)
def test_cutoff_descriptions(cutoff: Cutoff, text: str) -> None:
    assert cutoff.describe() == text


def stage(**corte: object) -> dict:
    return {"etapas": [{"criterio": "control", "corte": corte}]}


@pytest.mark.parametrize(
    ("data", "message"),
    [
        ([], "el plan debe ser un objeto JSON"),
        ({"etapa": []}, "clave desconocida en el plan: 'etapa'"),
        ({"preset": "control", "tamano_minimo": 3}, "un plan con 'preset' no admite otras claves"),
        ({"preset": "todo"}, "preset desconocido: 'todo'"),
        ({"etapas": {}}, "'etapas' debe ser una lista"),
        ({"etapas": ["control"]}, "la etapa 1 debe ser un objeto"),
        ({"etapas": [{"metrica": "similitud"}]}, "a la etapa 1 le falta 'criterio'"),
        ({"etapas": [{"criterio": "ast"}]}, "criterio desconocido en la etapa 1: 'ast'"),
        ({"etapas": [{"criterio": "control", "umbral": 1}]}, "clave desconocida en la etapa 1"),
        (
            {"etapas": [{"criterio": "control", "metrica": "f1"}]},
            "métrica desconocida en la etapa 1: 'f1'",
        ),
        ({"etapas": [{"criterio": "control", "corte": 0.5}]}, "debe ser un objeto"),
        (stage(tipo="fijo"), "tipo de corte desconocido en la etapa 1: 'fijo'"),
        (stage(tipo="absoluto"), "necesita un 'valor' numérico"),
        (stage(tipo="absoluto", valor="0.5"), "necesita un 'valor' numérico"),
        (stage(tipo="absoluto", valor=True), "necesita un 'valor' numérico"),
        (stage(tipo="absoluto", valor=1.5), "debe estar entre 0 y 1"),
        (stage(tipo="relativo", valor=-1), "no puede ser negativo"),
        (stage(tipo="mejores", valor=2.5), "debe ser un entero mayor o igual que 1"),
        (stage(tipo="mejores", valor=0), "debe ser un entero mayor o igual que 1"),
        ({"orden": "control"}, "'orden' debe ser un objeto"),
        ({"orden": {"por": "nada"}}, "criterio desconocido en 'orden': 'nada'"),
        ({"orden": {"por": "ponderado"}}, "el orden ponderado necesita 'pesos'"),
        ({"orden": {"por": "ponderado", "pesos": {"x": 1}}}, "criterio desconocido en 'pesos'"),
        ({"orden": {"por": "ponderado", "pesos": {"control": -1}}}, "número no negativo"),
        ({"orden": {"por": "ponderado", "pesos": {"control": 0}}}, "al menos un peso"),
        ({"orden": {"por": "control", "pesos": {"control": 1}}}, "solo se usa con el orden"),
        ({"tamano_minimo": 0}, "'tamano_minimo' debe ser un entero"),
        ({"tamano_minimo": True}, "'tamano_minimo' debe ser un entero"),
    ],
)
def test_errors_say_what_is_wrong(data: object, message: str) -> None:
    with pytest.raises(PlanError, match=re.escape(message)):
        parse_plan(data)
