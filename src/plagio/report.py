"""Self-contained HTML report (decision D7).

The ranking of pairs, the summary per submission and the loading errors are
static HTML. The code of every submission is embedded once as JSON, together
with its units and the matches of every pair, and ``assets/report.js`` builds
the side-by-side view of a pair when it is opened, so the file grows with the
number of submissions rather than with the number of pairs.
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

from plagio.analysis import DEFAULT_SIGMAS, PairResult, Threshold, relative_threshold
from plagio.labels import Label
from plagio.submissions import LoadError, Submission
from plagio.tree import Node
from plagio.units import Unit

# Only the line breaks Python itself recognises, so that line numbers agree
# with LibCST: ``str.splitlines`` would also split on form feeds and others.
_LINE_BREAK = re.compile(r"\r\n|\r|\n")


def render_report(
    submissions: Sequence[Submission],
    pairs: Sequence[PairResult],
    errors: Sequence[LoadError] = (),
    *,
    source: str = "",
    sigmas: float = DEFAULT_SIGMAS,
    generated_at: datetime | None = None,
) -> str:
    """Return the whole report as one HTML document."""
    index = {id(submission): k for k, submission in enumerate(submissions)}
    ordered = sorted(
        pairs,
        key=lambda pair: (-pair.comparison.similarity, index[id(pair.a)], index[id(pair.b)]),
    )
    similarity = relative_threshold((p.comparison.similarity for p in pairs), sigmas)
    coverage = relative_threshold(
        (c for p in pairs for c in (p.comparison.coverage_a, p.comparison.coverage_b)), sigmas
    )
    when = (generated_at or datetime.now()).strftime("%d/%m/%Y %H:%M")
    title = f"Reporte de plagio — {source}" if source else "Reporte de plagio"

    counts = [
        _plural(len(submissions), "entrega", "entregas"),
        _plural(len(pairs), "pareja", "parejas"),
    ]
    if errors:
        counts.append(_plural(len(errors), "error de carga", "errores de carga"))
    meta = [f"Generado el {when}", *counts]
    if source:
        meta.insert(0, f"Carpeta <code>{escape(source)}</code>")

    sections = [
        _pairs_section(ordered, index, similarity, coverage),
        _submissions_section(submissions, ordered, similarity, coverage),
    ]
    if errors:
        sections.append(_errors_section(errors))

    return _PAGE.format(
        title=escape(title),
        css=_asset("report.css"),
        meta=" · ".join(meta),
        threshold=_threshold_text(similarity, coverage, ordered),
        sections="\n".join(sections),
        data=_json_for_script(_payload(submissions, ordered, index)),
        js=_asset("report.js"),
    )


# Static sections -----------------------------------------------------------


def _pairs_section(
    ordered: Sequence[PairResult],
    index: dict[int, int],
    similarity: Threshold,
    coverage: Threshold,
) -> str:
    rows = []
    for rank, pair in enumerate(ordered):
        c = pair.comparison
        flagged = similarity.exceeded_by(c.similarity)
        rows.append(
            f'<tr data-pair="{rank}"{_class("sospechosa", flagged)}>'
            f'<td data-value="{rank + 1}">{rank + 1}</td>'
            f'<td><a href="#pareja-{rank}">{escape(pair.a.name)}</a></td>'
            f"<td>{escape(pair.b.name)}</td>"
            f"{_score_cell(c.similarity, flagged)}"
            f"{_score_cell(c.coverage_a, coverage.exceeded_by(c.coverage_a))}"
            f"{_score_cell(c.coverage_b, coverage.exceeded_by(c.coverage_b))}"
            f'<td data-value="{len(c.matches)}">{len(c.matches)}</td>'
            "</tr>"
        )
    if not rows:
        return _SECTION.format(
            id="parejas", title="Parejas", body="<p>No hay parejas que comparar.</p>"
        )
    body = (
        '<p class="ayuda">Pulsa una fila para ver sus unidades emparejadas lado a lado, '
        "o una cabecera para ordenar.</p>"
        '<table class="ordenable" id="tabla-parejas"><thead><tr>'
        '<th data-type="num">#</th>'
        '<th data-type="text">Entrega A</th>'
        '<th data-type="text">Entrega B</th>'
        '<th data-type="num" aria-sort="descending">Similitud</th>'
        '<th data-type="num">Cobertura de A</th>'
        '<th data-type="num">Cobertura de B</th>'
        '<th data-type="num">Unidades emparejadas</th>'
        f"</tr></thead><tbody>{''.join(rows)}</tbody></table>"
    )
    return _SECTION.format(id="parejas", title="Parejas", body=body)


def _submissions_section(
    submissions: Sequence[Submission],
    ordered: Sequence[PairResult],
    similarity: Threshold,
    coverage: Threshold,
) -> str:
    # ``ordered`` goes from most to least similar, so the first pair seen for
    # a submission is its closest one.
    closest: dict[int, tuple[int, PairResult]] = {}
    for rank, pair in enumerate(ordered):
        closest.setdefault(id(pair.a), (rank, pair))
        closest.setdefault(id(pair.b), (rank, pair))

    rows = []
    for submission in submissions:
        cells = (
            f"<td>{escape(submission.name)}</td>"
            f'<td data-value="{len(submission.files)}">{len(submission.files)}</td>'
            f'<td data-value="{len(submission.units)}">{len(submission.units)}</td>'
        )
        if id(submission) in closest:
            rank, pair = closest[id(submission)]
            is_a = pair.a is submission
            other = pair.b if is_a else pair.a
            c = pair.comparison
            own = c.coverage_a if is_a else c.coverage_b
            cells += (
                f'<td><a href="#pareja-{rank}">{escape(other.name)}</a></td>'
                f"{_score_cell(c.similarity, similarity.exceeded_by(c.similarity))}"
                f"{_score_cell(own, coverage.exceeded_by(own))}"
            )
        else:
            cells += '<td>—</td><td data-value="-1">—</td><td data-value="-1">—</td>'
        rows.append(f"<tr>{cells}</tr>")
    body = (
        '<p class="ayuda">La pareja más parecida de cada entrega, y qué parte de la '
        "entrega cubre esa pareja.</p>"
        '<table class="ordenable"><thead><tr>'
        '<th data-type="text" aria-sort="ascending">Entrega</th>'
        '<th data-type="num">Archivos</th>'
        '<th data-type="num">Unidades</th>'
        '<th data-type="text">Más parecida</th>'
        '<th data-type="num">Similitud</th>'
        '<th data-type="num">Su cobertura</th>'
        f"</tr></thead><tbody>{''.join(rows)}</tbody></table>"
    )
    return _SECTION.format(id="entregas", title="Entregas", body=body)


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


def _threshold_text(
    similarity: Threshold, coverage: Threshold, ordered: Sequence[PairResult]
) -> str:
    if not ordered:
        return ""
    k = f"{similarity.sigmas:g}"
    text = (
        f"Se resaltan las parejas cuya similitud supera la media más {k} desviaciones "
        f"típicas: {_percent(similarity.mean)} + {k} × {_percent(similarity.std)} = "
        f"<strong>{_percent(similarity.value)}</strong>."
    )
    if similarity.reachable:
        flagged = sum(similarity.exceeded_by(p.comparison.similarity) for p in ordered)
        text += f" {_plural(flagged, 'pareja lo supera', 'parejas lo superan')}."
    else:
        pairs, students = _minimum_for(similarity.sigmas)
        text += (
            f" Con {_plural(similarity.count, 'pareja', 'parejas')} ninguna puede superarlo; "
            f"hacen falta al menos {pairs} parejas ({students} entregas)."
        )
    text += f" Las coberturas se resaltan con la misma regla: umbral {_percent(coverage.value)}."
    return text


def _minimum_for(sigmas: float) -> tuple[int, int]:
    """Fewest pairs, and submissions giving them, for which an outlier is possible."""
    pairs = 2
    while (pairs - 1) / math.sqrt(pairs) <= sigmas:
        pairs += 1
    students = 2
    while students * (students - 1) // 2 < pairs:
        students += 1
    return pairs, students


def _score_cell(value: float, highlighted: bool) -> str:
    return f'<td data-value="{value:.4f}"{_class("alta", highlighted)}>{_percent(value)}</td>'


def _class(name: str, condition: bool) -> str:
    return f' class="{name}"' if condition else ""


def _percent(value: float) -> str:
    # Rounded like ``Math.round`` on the 4-decimal value of the JSON, so the
    # ranking and the detail view never disagree by one point.
    return f"{math.floor(round(value, 4) * 100 + 0.5)} %"


def _plural(count: int, singular: str, plural: str) -> str:
    return f"{count} {singular if count == 1 else plural}"


# Data for the detail view --------------------------------------------------


def _payload(
    submissions: Sequence[Submission], ordered: Sequence[PairResult], index: dict[int, int]
) -> dict[str, Any]:
    unit_index: dict[int, int] = {}
    entries = []
    for submission in submissions:
        file_index = {f.path: k for k, f in enumerate(submission.files)}
        units = []
        for k, unit in enumerate(submission.units):
            unit_index[id(unit)] = k
            units.append(
                {
                    "name": unit.name,
                    "file": file_index[unit.file],
                    "size": unit.size,
                    "ranges": unit_ranges(unit),
                }
            )
        entries.append(
            {
                "name": submission.name,
                "files": [{"path": f.path, "lines": split_lines(f.text)} for f in submission.files],
                "units": units,
            }
        )

    pairs = [
        {
            "a": index[id(pair.a)],
            "b": index[id(pair.b)],
            "similarity": round(pair.comparison.similarity, 4),
            "coverageA": round(pair.comparison.coverage_a, 4),
            "coverageB": round(pair.comparison.coverage_b, 4),
            "matches": [
                [unit_index[id(m.a)], unit_index[id(m.b)], round(m.similarity, 4)]
                for m in pair.comparison.matches
            ],
        }
        for pair in ordered
    ]
    return {"submissions": entries, "pairs": pairs}


def unit_ranges(unit: Unit) -> list[list[int]]:
    """Source line ranges ``[start, end]`` to show for a unit, both inclusive.

    A function is one range. The module unit is spread over the file, so it
    shows the lines of its top-level structures, and of the classes only their
    header and the structures left in them, merging ranges that touch.
    """
    tree = unit.tree
    if tree.label is not Label.START:
        return [[tree.start_line, tree.end_line]]
    merged: list[list[int]] = []
    for start, end in sorted(_module_spans(tree)):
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
<p class="umbral">{threshold}</p>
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
