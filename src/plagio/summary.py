"""Short summaries of a comparison: Markdown for the Actions run page, and
JSON metadata for the index of published reports (D14)."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from plagio.criteria import CRITERIA
from plagio.extraction import Extraction
from plagio.pipeline import PlanResult
from plagio.plan import METRICS, plan_to_json
from plagio.submissions import LoadError

TOP_PAIRS = 10


def markdown_summary(
    result: PlanResult,
    errors: Sequence[LoadError] = (),
    *,
    title: str = "Reporte de plagio",
    report_url: str = "",
) -> str:
    lines = [f"## {_md(title)}", ""]
    lines.append(
        f"{len(result.submissions)} entregas · {len(result.pairs)} parejas"
        + (f" · {len(errors)} errores de carga" if errors else "")
    )
    if report_url:
        lines += ["", f"**[Abrir el reporte]({report_url})**"]

    if result.stages:
        lines += ["", "| Etapa | Criterio | Métrica | Corte | Parejas |", "|---|---|---|---|---|"]
        for number, stage in enumerate(result.stages, start=1):
            cutoff = stage.stage.cutoff.describe()
            if stage.threshold is not None and stage.stage.cutoff.kind == "relativo":
                cutoff += f" ({stage.threshold * 100:.0f} %)"
            lines.append(
                f"| {number} | {CRITERIA[stage.stage.criterion].title} | "
                f"{METRICS[stage.stage.metric]} | {cutoff} | {stage.before} → {stage.after} |"
            )

    top = [pair for pair in result.pairs if pair.score is not None][:TOP_PAIRS]
    if top:
        lines += [
            "",
            "| # | Entrega A | Entrega B | Puntuación | Resaltada |",
            "|---|---|---|---|---|",
        ]
        for rank, pair in enumerate(top, start=1):
            score = pair.score or 0.0
            lines.append(
                f"| {rank} | {_md(pair.a.name)} | {_md(pair.b.name)} | "
                f"{score * 100:.0f} % | {'sí' if pair.flagged else ''} |"
            )

    lines += _errors(errors)
    return "\n".join(lines) + "\n"


def _errors(errors: Sequence[LoadError]) -> list[str]:
    if not errors:
        return []
    return [
        "",
        "<details><summary>Errores de carga</summary>",
        "",
        *(f"- {_md(_where(e))}: {_md(e.message)}" for e in errors),
        "",
        "</details>",
    ]


def extraction_summary(extraction: Extraction) -> str:
    """What an extraction holds, for the page of its Actions run."""
    title = f"Extracción {extraction.name}" if extraction.name else "Extracción"
    lines = [
        f"## {_md(title)}",
        "",
        f"{len(extraction.submissions)} entregas"
        + (f" · {len(extraction.errors)} errores de carga" if extraction.errors else ""),
    ]
    if extraction.submissions:
        lines += [
            "",
            "| Entrega | Origen | Commit | Archivos | Unidades |",
            "|---|---|---|---|---|",
        ]
        for submission in extraction.submissions:
            lines.append(
                f"| {_md(submission.name)} | {_md(submission.origin)} | "
                f"{_md(submission.commit[:7])} | {len(submission.files)} | "
                f"{len(submission.units)} |"
            )
    lines += _errors(extraction.errors)
    return "\n".join(lines) + "\n"


def metadata(
    result: PlanResult,
    errors: Sequence[LoadError] = (),
    *,
    name: str = "",
    created: str = "",
) -> dict[str, Any]:
    """What the index of reports shows about one report."""
    return {
        "nombre": name,
        "creado": created,
        "entregas": len(result.submissions),
        "parejas": len(result.pairs),
        "resaltadas": sum(pair.flagged for pair in result.pairs),
        "errores": len(errors),
        "criterios": plan_to_json(result.plan),
    }


def _where(error: LoadError) -> str:
    # A single-file submission is named after its file: no need to repeat it.
    if error.file and error.file != error.submission:
        return f"{error.submission}/{error.file}"
    return error.submission


def _md(text: str) -> str:
    """Text safe inside a Markdown table cell: no pipes, no HTML, no line breaks."""
    return (
        text.replace("\\", "\\\\")
        .replace("|", "\\|")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
        .replace("\r", " ")
        .replace("\n", " ")
    )
