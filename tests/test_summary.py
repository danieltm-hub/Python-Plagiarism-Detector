from conftest import tiny

from plagio.pipeline import run_plan
from plagio.plan import Cutoff, Plan, Ranking, Stage, plan_to_json
from plagio.submissions import LoadError
from plagio.summary import markdown_summary, metadata


def result(scripted):
    scripted(control={("a|b", "c"): 0.9, ("a|b", "d"): 0.2, ("c", "d"): 0.5})
    plan = Plan((Stage("control", cutoff=Cutoff("absoluto", 0.8)),), Ranking("control"))
    return run_plan([tiny("a|b"), tiny("c"), tiny("d")], plan)


def test_markdown_summary(scripted) -> None:
    text = markdown_summary(
        result(scripted),
        [LoadError("eva.py", "eva.py", "error de sintaxis"), LoadError("<x>", "a.py", "roto")],
        title="Tarea 1",
        report_url="https://ejemplo.github.io/plagio/reportes/1/",
    )

    assert text.startswith("## Tarea 1\n\n3 entregas · 3 parejas · 2 errores de carga\n")
    assert "**[Abrir el reporte](https://ejemplo.github.io/plagio/reportes/1/)**" in text
    assert "| 1 | Flujo de control | similitud | ≥ 80 % | 3 → 1 |" in text
    assert "| 1 | a\\|b | c | 90 % | sí |" in text
    assert "| 3 | a\\|b | d | 20 % |  |" in text
    assert "- eva.py: error de sintaxis" in text
    assert "- &lt;x&gt;/a.py: roto" in text


def test_metadata(scripted) -> None:
    outcome = result(scripted)

    data = metadata(outcome, [], name="tarea", created="2026-12-19T10:00:00Z")

    assert data == {
        "nombre": "tarea",
        "creado": "2026-12-19T10:00:00Z",
        "entregas": 3,
        "parejas": 3,
        "resaltadas": 1,
        "errores": 0,
        "criterios": plan_to_json(outcome.plan),
    }
