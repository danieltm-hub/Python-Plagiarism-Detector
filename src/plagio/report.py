"""Self-contained HTML report (decisions D7 and D13).

The plan followed, the ranking of pairs, the summary per submission and the
loading errors are static HTML. The code of every submission is embedded once
as JSON, together with its units and the matches of every pair for every
criterion computed, and ``assets/report.js`` builds the side-by-side view of a
pair when it is opened, so the file grows with the number of submissions
rather than with the number of pairs.
"""

from __future__ import annotations

import json
import math
import re
from collections.abc import Iterator, Sequence
from datetime import datetime
from html import escape
from importlib.resources import files
from typing import Any

from plagio.analysis import Threshold
from plagio.criteria import CRITERIA
from plagio.labels import Label
from plagio.pipeline import PairOutcome, PlanResult, StageSummary
from plagio.plan import METRICS, WEIGHTED, Plan
from plagio.submissions import LoadError, Submission
from plagio.tree import Node
from plagio.units import Unit

# Only the line breaks Python itself recognises, so that line numbers agree
# with LibCST: ``str.splitlines`` would also split on form feeds and others.
_LINE_BREAK = re.compile(r"\r\n|\r|\n")
NBSP = "\u00a0"


def render_report(
    result: PlanResult,
    errors: Sequence[LoadError] = (),
    *,
    source: str = "",
    source_kind: str = "Carpeta",
    generated_at: datetime | None = None,
) -> str:
    """Return the whole report as one HTML document.

    ``source`` names what was analysed (a folder, an extraction), and
    ``source_kind`` says which of the two it is.
    """
    submissions = result.submissions
    index = {id(submission): k for k, submission in enumerate(submissions)}
    computed = [key for key in result.plan.criteria() if _was_computed(result, key)]
    when = (generated_at or datetime.now()).strftime("%d/%m/%Y %H:%M")
    title = f"Reporte de plagio — {source}" if source else "Reporte de plagio"

    meta = [f"Generado el {when}"]
    if source:
        meta.insert(0, f"{escape(source_kind)} <code>{escape(source)}</code>")
    meta.append(_plural(len(submissions), "entrega", "entregas"))
    meta.append(_plural(len(result.pairs), "pareja", "parejas"))
    if errors:
        meta.append(_plural(len(errors), "error de carga", "errores de carga"))

    sections = [
        _plan_section(result),
        _pairs_section(result, index, computed),
        _submissions_section(result),
    ]
    if errors:
        sections.append(_errors_section(errors))

    return _PAGE.format(
        title=escape(title),
        css=_asset("report.css"),
        meta=" · ".join(meta),
        sections="\n".join(sections),
        data=_json_for_script(_payload(result, index, computed)),
        js=_asset("report.js"),
    )


def _was_computed(result: PlanResult, criterion: str) -> bool:
    return any(criterion in pair.comparisons for pair in result.pairs)


# Static sections -----------------------------------------------------------------


def _plan_section(result: PlanResult) -> str:
    plan = result.plan
    items = [_stage_text(number, summary) for number, summary in enumerate(result.stages, 1)]
    body = f"<ol>{''.join(f'<li>{item}</li>' for item in items)}</ol>" if items else ""
    if not result.pairs:
        body += "<p>No hay parejas que comparar.</p>"
    body += f"<p>Orden final: {_ranking_text(plan)}.</p>"

    flagged = sum(pair.flagged for pair in result.pairs)
    if plan.filters:
        body += (
            f"<p>Se resaltan las parejas que superan todas las etapas: "
            f"<strong>{_plural(flagged, 'pareja', 'parejas')}</strong>.</p>"
        )
    elif plan.stages:
        body += "<p>Ninguna etapa filtra, así que no se resalta ninguna pareja.</p>"
    body += (
        f'<p class="ayuda">Tamaño mínimo de unidad: {plan.min_size} (nodos del árbol de '
        "control o sentencias del grafo de datos, según el criterio). Las columnas de cada "
        "criterio muestran su similitud; las coberturas están en el detalle.</p>"
    )
    return _SECTION.format(id="criterios", title="Criterios", body=body)


def _stage_text(number: int, summary: StageSummary) -> str:
    stage = summary.stage
    criterion = CRITERIA[stage.criterion]
    text = (
        f"<strong>{escape(criterion.title)}</strong>, {escape(METRICS[stage.metric])}, "
        f"{escape(stage.cutoff.describe()).replace(' %', NBSP + '%')}"
    )
    statistics = summary.statistics
    if statistics is not None and statistics.sigmas:
        k = f"{statistics.sigmas:g}"
        text += (
            f" ({_percent(statistics.mean)} + {k} × {_percent(statistics.std)} = "
            f"{_percent(statistics.value)})"
        )
    elif statistics is not None:
        text += f" ({_percent(statistics.value)})"
    elif summary.threshold is not None and stage.cutoff.kind == "mejores":
        text += f" (la última, {_percent(summary.threshold)})"
    text += f": {summary.before} → <strong>{summary.after}</strong> parejas."
    if statistics is not None and summary.before and not statistics.reachable:
        text += f" {_unreachable_text(statistics)}"
    return f"Etapa {number}: {text}"


def _unreachable_text(statistics: Threshold) -> str:
    pairs, students = _minimum_for(statistics.sigmas)
    return (
        f"Con {_plural(statistics.count, 'pareja', 'parejas')} ninguna puede superar "
        f"media + {statistics.sigmas:g}σ; hacen falta al menos {pairs} parejas "
        f"({students} entregas)."
    )


def _ranking_text(plan: Plan) -> str:
    ranking = plan.ranking
    metric = escape(METRICS[ranking.metric])
    if ranking.by != WEIGHTED:
        return f"{escape(CRITERIA[ranking.by].title)} ({metric})"
    total = sum(ranking.weights.values())
    parts = ", ".join(
        f"{escape(CRITERIA[key].title)} {_percent(weight / total)}"
        for key, weight in ranking.weights.items()
    )
    return f"media ponderada de la {metric}: {parts}"


def _pairs_section(result: PlanResult, index: dict[int, int], computed: list[str]) -> str:
    if not result.pairs:
        return ""
    stages = len(result.plan.stages)
    headers = [
        '<th data-type="num">#</th>',
        '<th data-type="text">Entrega A</th>',
        '<th data-type="text">Entrega B</th>',
        '<th data-type="num" aria-sort="descending">Puntuación</th>',
        *(f'<th data-type="num">{escape(CRITERIA[key].title)}</th>' for key in computed),
    ]
    if stages:
        headers.append('<th data-type="num">Etapas</th>')

    rows = []
    for rank, pair in enumerate(result.pairs):
        cells = [
            f'<td data-value="{rank + 1}">{rank + 1}</td>',
            f'<td><a href="#pareja-{rank}">{escape(pair.a.name)}</a></td>',
            f"<td>{escape(pair.b.name)}</td>",
            _score_cell(pair.score, pair.flagged),
        ]
        for key in computed:
            comparison = pair.comparisons.get(key)
            cells.append(_score_cell(comparison.similarity if comparison else None, False))
        if stages:
            cells.append(
                f'<td data-value="{pair.stages_passed}">{pair.stages_passed}/{stages}</td>'
            )
        rows.append(
            f'<tr data-pair="{rank}"{_class("sospechosa", pair.flagged)}>{"".join(cells)}</tr>'
        )

    body = (
        '<p class="ayuda">Pulsa una fila para ver sus unidades emparejadas lado a lado, '
        "o una cabecera para ordenar.</p>"
        f'<table class="ordenable" id="tabla-parejas"><thead><tr>{"".join(headers)}</tr>'
        f"</thead><tbody>{''.join(rows)}</tbody></table>"
    )
    return _SECTION.format(id="parejas", title="Parejas", body=body)


def _submissions_section(result: PlanResult) -> str:
    # Pairs are in final order, so the first one seen for a submission is its closest.
    closest: dict[int, tuple[int, PairOutcome]] = {}
    for rank, pair in enumerate(result.pairs):
        closest.setdefault(id(pair.a), (rank, pair))
        closest.setdefault(id(pair.b), (rank, pair))
    show_origin = any(submission.origin for submission in result.submissions)

    rows = []
    for submission in result.submissions:
        # Units large enough for at least one of the criteria of the plan.
        compared = {
            id(unit)
            for key in result.plan.criteria()
            for unit in result.eligible_units(submission, key)
        }
        cells = f"<td>{escape(submission.name)}</td>"
        if show_origin:
            cells += f"<td>{_origin_cell(submission)}</td>"
        cells += (
            f'<td data-value="{len(submission.files)}">{len(submission.files)}</td>'
            f'<td data-value="{len(compared)}">{len(compared)}</td>'
        )
        if id(submission) in closest:
            rank, pair = closest[id(submission)]
            other = pair.b if pair.a is submission else pair.a
            cells += (
                f'<td><a href="#pareja-{rank}">{escape(other.name)}</a></td>'
                f"{_score_cell(pair.score, pair.flagged)}"
            )
        else:
            cells += '<td>—</td><td data-value="-1">—</td>'
        rows.append(f"<tr>{cells}</tr>")

    origin_header = '<th data-type="text">Origen</th>' if show_origin else ""
    body = (
        '<p class="ayuda">La pareja mejor situada de cada entrega en el orden final. '
        "Las unidades son las que alcanzan el tamaño mínimo en algún criterio.</p>"
        '<table class="ordenable"><thead><tr>'
        '<th data-type="text" aria-sort="ascending">Entrega</th>'
        f"{origin_header}"
        '<th data-type="num">Archivos</th>'
        '<th data-type="num">Unidades</th>'
        '<th data-type="text">Más parecida</th>'
        '<th data-type="num">Puntuación</th>'
        f"</tr></thead><tbody>{''.join(rows)}</tbody></table>"
    )
    return _SECTION.format(id="entregas", title="Entregas", body=body)


def _origin_cell(submission: Submission) -> str:
    if not submission.origin:
        return ""
    text = escape(submission.origin)
    if submission.origin.startswith("https://"):
        text = f'<a href="{escape(submission.origin)}" rel="noreferrer">{text}</a>'
    if submission.commit:
        text += f" <code>{escape(submission.commit[:7])}</code>"
    return text


def _errors_section(errors: Sequence[LoadError]) -> str:
    rows = "".join(
        f"<tr><td>{escape(e.submission)}</td>"
        f"<td>{escape(e.file) if e.file else '(toda la entrega)'}</td>"
        f"<td>{escape(e.message)}</td></tr>"
        for e in errors
    )
    body = (
        '<p class="ayuda">Archivos y entregas que se dejaron fuera del análisis.</p>'
        "<table><thead><tr><th>Entrega</th><th>Archivo</th><th>Motivo</th></tr></thead>"
        f"<tbody>{rows}</tbody></table>"
    )
    return _SECTION.format(id="errores", title="Errores de carga", body=body)


def _minimum_for(sigmas: float) -> tuple[int, int]:
    """Fewest pairs, and submissions giving them, for which an outlier is possible."""
    pairs = 2
    while (pairs - 1) / math.sqrt(pairs) <= sigmas:
        pairs += 1
    students = 2
    while students * (students - 1) // 2 < pairs:
        students += 1
    return pairs, students


def _score_cell(value: float | None, highlighted: bool) -> str:
    if value is None:
        return '<td data-value="-1">—</td>'
    return f'<td data-value="{value:.4f}"{_class("alta", highlighted)}>{_percent(value)}</td>'


def _class(name: str, condition: bool) -> str:
    return f' class="{name}"' if condition else ""


def _percent(value: float) -> str:
    # Rounded like ``Math.round`` on the 4-decimal value of the JSON, so the
    # tables and the detail view never disagree by one point.
    return f"{math.floor(round(value, 4) * 100 + 0.5)} %"


def _plural(count: int, singular: str, plural: str) -> str:
    return f"{count} {singular if count == 1 else plural}"


# Data for the detail view --------------------------------------------------------


def _payload(result: PlanResult, index: dict[int, int], computed: list[str]) -> dict[str, Any]:
    unit_index: dict[int, int] = {}
    entries = []
    for submission in result.submissions:
        file_index = {f.path: k for k, f in enumerate(submission.files)}
        units = []
        for k, unit in enumerate(submission.units):
            unit_index[id(unit)] = k
            units.append(
                {
                    "name": unit.name,
                    "file": file_index[unit.file],
                    "sizes": {key: CRITERIA[key].size(unit) for key in computed},
                    "ranges": unit_ranges(unit),
                }
            )
        eligible = {
            key: [unit_index[id(u)] for u in result.eligible_units(submission, key)]
            for key in computed
        }
        entries.append(
            {
                "name": submission.name,
                "origin": submission.origin,
                "files": [{"path": f.path, "lines": split_lines(f.text)} for f in submission.files],
                "units": units,
                "eligible": eligible,
            }
        )

    pairs = [
        {
            "a": index[id(pair.a)],
            "b": index[id(pair.b)],
            "score": None if pair.score is None else round(pair.score, 4),
            "flagged": pair.flagged,
            "comparisons": {
                key: {
                    "similarity": round(comparison.similarity, 4),
                    "coverageA": round(comparison.coverage_a, 4),
                    "coverageB": round(comparison.coverage_b, 4),
                    "matches": [
                        [unit_index[id(m.a)], unit_index[id(m.b)], round(m.similarity, 4)]
                        for m in comparison.matches
                    ],
                }
                for key, comparison in pair.comparisons.items()
            },
        }
        for pair in result.pairs
    ]
    criteria = [
        {
            "key": key,
            "title": CRITERIA[key].title,
            "unit": "nodos" if key == "control" else "sentencias",
        }
        for key in computed
    ]
    ranking = result.plan.ranking
    return {
        "criteria": criteria,
        "ranking": ranking.criteria()[0] if ranking.by == WEIGHTED else ranking.by,
        "submissions": entries,
        "pairs": pairs,
    }


def unit_ranges(unit: Unit) -> list[list[int]]:
    """Source line ranges ``[start, end]`` to show for a unit, both inclusive.

    A function is one range. The module unit is spread over the file, so it
    shows the lines of its top-level structures, and of the classes only their
    header and the structures left in them, merging ranges that touch.
    """
    tree = unit.tree
    if tree.label is not Label.START:
        return [[tree.start_line, tree.end_line]]
    spans = list(_module_spans(tree)) + [(line, line) for line in unit.graph.lines]
    merged: list[list[int]] = []
    for start, end in sorted(spans):
        if merged and start <= merged[-1][1] + 1:
            merged[-1][1] = max(merged[-1][1], end)
        else:
            merged.append([start, end])
    return merged


def _module_spans(node: Node) -> Iterator[tuple[int, int]]:
    for child in node.children:
        if child.label is Label.CLASS:
            yield child.start_line, child.start_line
            yield from _module_spans(child)
        else:
            yield child.start_line, child.end_line


def split_lines(text: str) -> list[str]:
    """Split source code into lines the way Python numbers them."""
    lines = _LINE_BREAK.split(text)
    if lines and lines[-1] == "":
        lines.pop()
    return lines


def _json_for_script(data: dict[str, Any]) -> str:
    """JSON safe inside ``<script>``: no ``</script>`` or ``<!--`` can appear."""
    return json.dumps(data, ensure_ascii=False, separators=(",", ":")).replace("<", "\\u003c")


def _asset(name: str) -> str:
    return files("plagio").joinpath("assets", name).read_text(encoding="utf-8")


_SECTION = '<section id="{id}"><h2>{title}</h2>{body}</section>'

_PAGE = """<!DOCTYPE html>
<html lang="es">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{title}</title>
<style>
{css}
</style>
</head>
<body>
<main id="principal">
<header>
<h1>Reporte de plagio</h1>
<p class="meta">{meta}</p>
<noscript><p class="aviso">El detalle de cada pareja necesita JavaScript; sin él solo se ven
las tablas.</p></noscript>
</header>
{sections}
</main>
<section id="detalle" hidden></section>
<script type="application/json" id="datos">{data}</script>
<script>
{js}
</script>
</body>
</html>
"""
