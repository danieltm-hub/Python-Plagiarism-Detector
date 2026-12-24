"""Command line (decisions D9 and D10).

- ``plagio <carpeta>``: load, compare and report in one go.
- ``plagio-extraer``: clone repositories (or read a folder) into an extraction.
- ``plagio-comparar``: run a plan of criteria over an extraction.
- ``plagio-publicar``: place a report in a checkout of the results branch.

Progress, loading errors and warnings go to stderr; the path of what was
written goes to stdout, so that scripts can capture it.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time
import webbrowser
from collections.abc import Iterable, Sequence
from dataclasses import replace
from pathlib import Path
from typing import Any, NoReturn, TextIO

from plagio import extraction
from plagio.analysis import DEFAULT_SIGMAS
from plagio.criteria import CRITERIA
from plagio.pipeline import PlanResult, run_plan
from plagio.plan import PRESETS, Plan, PlanError, default_plan, parse_plan
from plagio.publish import PublishError, publish
from plagio.report import render_report
from plagio.submissions import LoadError, Submission, load_submissions
from plagio.summary import extraction_summary, markdown_summary, metadata
from plagio.units import DEFAULT_MIN_UNIT_SIZE

PROG = "plagio"

# argparse only speaks English; these are the messages a user can trigger with
# the options defined here (allow_abbrev is off, so no "ambiguous option").
_TRANSLATIONS = [
    (r"the following arguments are required: (.+)", r"faltan argumentos obligatorios: \1"),
    (r"unrecognized arguments: (.+)", r"argumentos no reconocidos: \1"),
    (r"one of the arguments (.+) is required", r"uno de los argumentos \1 es obligatorio"),
    (r"argument (\S+): not allowed with argument (\S+)", r"\1 no se puede usar con \2"),
    (r"argument (\S+): expected one argument", r"la opción \1 necesita un valor"),
    (r"argument (\S+): (.+)", r"\1: \2"),
]


class _SpanishHelpFormatter(argparse.HelpFormatter):
    def add_usage(
        self,
        usage: str | None,
        actions: Iterable[argparse.Action],
        groups: Iterable[Any],
        prefix: str | None = None,
    ) -> None:
        super().add_usage(usage, actions, groups, prefix="uso: " if prefix is None else prefix)


class _SpanishArgumentParser(argparse.ArgumentParser):
    def error(self, message: str) -> NoReturn:
        for pattern, replacement in _TRANSLATIONS:
            translated, count = re.subn(f"^{pattern}$", replacement, message)
            if count:
                message = translated
                break
        self.print_usage(sys.stderr)
        self.exit(2, f"{self.prog}: error: {message}\n")


def _non_negative_number(text: str) -> float:
    try:
        value = float(text)
    except ValueError:
        raise argparse.ArgumentTypeError(f"no es un número: {text!r}") from None
    if not value >= 0:  # Also rejects NaN.
        raise argparse.ArgumentTypeError(f"debe ser mayor o igual que 0: {text}")
    return value


def _positive_integer(text: str) -> int:
    try:
        value = int(text)
    except ValueError:
        raise argparse.ArgumentTypeError(f"no es un número entero: {text!r}") from None
    if value < 1:
        raise argparse.ArgumentTypeError(f"debe ser 1 o más: {text}")
    return value


def _workers(text: str) -> int:
    try:
        value = int(text)
    except ValueError:
        raise argparse.ArgumentTypeError(f"no es un número entero: {text!r}") from None
    if value < 0:
        raise argparse.ArgumentTypeError(f"debe ser 0 (todos los núcleos) o más: {text}")
    return value


def _new_parser(prog: str, description: str, epilog: str = "") -> argparse.ArgumentParser:
    return _SpanishArgumentParser(
        prog=prog,
        description=description,
        epilog=epilog or None,
        formatter_class=_SpanishHelpFormatter,
        add_help=False,
        allow_abbrev=False,
    )


def _add_workers_option(options: Any, what: str) -> None:
    options.add_argument(
        "--procesos",
        type=_workers,
        default=1,
        metavar="N",
        help=f"procesos para {what} (0: uno por núcleo; por defecto, 1)",
    )


def _add_plan_options(options: Any, workers_for: str = "comparar") -> None:
    options.add_argument(
        "--criterios",
        metavar="PLAN",
        help=(
            "archivo JSON con el plan de criterios, o el nombre de un preset "
            f"({', '.join(PRESETS)}); por defecto, solo control con corte relativo"
        ),
    )
    _add_workers_option(options, workers_for)


def _help_option(options: Any) -> None:
    options.add_argument("-h", "--ayuda", action="help", help="muestra esta ayuda y termina")


def build_parser() -> argparse.ArgumentParser:
    parser = _new_parser(
        PROG,
        "Detector de plagio para código Python. Compara entre sí las entregas de "
        "una carpeta y genera un reporte HTML.",
        "Cada elemento de la carpeta es una entrega: un archivo .py o una subcarpeta "
        "con todos sus .py.",
    )
    arguments = parser.add_argument_group("argumentos")
    arguments.add_argument("carpeta", type=Path, help="carpeta con las entregas")
    options = parser.add_argument_group("opciones")
    options.add_argument(
        "-o",
        "--salida",
        type=Path,
        metavar="RUTA",
        help="archivo HTML del reporte (por defecto, reporte-<carpeta>.html en la carpeta actual)",
    )
    _add_plan_options(options, "analizar y comparar")
    _add_default_plan_options(options)
    options.add_argument(
        "--abrir", action="store_true", help="abre el reporte en el navegador al terminar"
    )
    _help_option(options)
    return parser


def _add_default_plan_options(options: Any) -> None:
    options.add_argument(
        "--desviaciones",
        type=_non_negative_number,
        metavar="K",
        help=(
            "sin --criterios: resalta las parejas cuya similitud supera la media más K "
            f"desviaciones típicas (por defecto, {DEFAULT_SIGMAS:g})"
        ),
    )
    options.add_argument(
        "--tamano-minimo",
        type=_positive_integer,
        metavar="N",
        help=(
            "descarta las unidades con menos de N nodos del árbol de control (o sentencias "
            f"del grafo de datos); por defecto, {DEFAULT_MIN_UNIT_SIZE} o el valor del plan"
        ),
    )


def main(argv: Sequence[str] | None = None) -> int:
    _tolerant_streams()
    parser = build_parser()
    args = parser.parse_args(argv)
    folder: Path = args.carpeta
    if not folder.is_dir():
        parser.error(f"no es una carpeta: {folder}")
    plan = _plan_from_args(parser, args)
    output: Path = args.salida or Path(_default_output_name(folder))

    _info(f"Cargando entregas de {folder}...")
    # Units of every size: each criterion applies the minimum with its own measure.
    loaded = load_submissions(folder, 1, args.procesos)
    _report_loading(loaded.submissions, loaded.errors)
    result = _run(loaded.submissions, plan, args.procesos)

    html = render_report(result, loaded.errors, source=folder.resolve().name or str(folder))
    if not _write(output, html):
        return 1
    path = output.resolve()
    print(f"Reporte guardado en {path}")
    if args.abrir:
        webbrowser.open(path.as_uri())
    return 0


# plagio-extraer ------------------------------------------------------------------


def build_extract_parser() -> argparse.ArgumentParser:
    parser = _new_parser(
        "plagio-extraer",
        "Clona repositorios de GitHub (o lee una carpeta de entregas) y guarda sus "
        "unidades, árboles de control y grafos de datos en un JSON.",
        "Lista de repositorios: una línea por entrega, 'URL' o 'nombre URL'; '#' empieza "
        "un comentario. Si existe la variable PLAGIO_TOKEN, se usa para clonar "
        "repositorios privados.",
    )
    source = parser.add_argument_group("origen (uno de los dos)").add_mutually_exclusive_group(
        required=True
    )
    source.add_argument("--repos", type=Path, metavar="LISTA", help="archivo con los repositorios")
    source.add_argument("--carpeta", type=Path, metavar="RUTA", help="carpeta con las entregas")
    options = parser.add_argument_group("opciones")
    options.add_argument(
        "-o", "--salida", type=Path, required=True, metavar="RUTA", help="JSON de la extracción"
    )
    options.add_argument("--nombre", default="", help="nombre de la extracción")
    options.add_argument("--resumen", type=Path, metavar="RUTA", help="resumen en Markdown")
    _add_workers_option(options, "analizar los archivos")
    _help_option(options)
    return parser


def main_extract(argv: Sequence[str] | None = None) -> int:
    _tolerant_streams()
    parser = build_extract_parser()
    args = parser.parse_args(argv)

    if args.carpeta is not None:
        if not args.carpeta.is_dir():
            parser.error(f"no es una carpeta: {args.carpeta}")
        _info(f"Cargando entregas de {args.carpeta}...")
        result = extraction.extract_folder(args.carpeta, args.nombre, args.procesos)
    else:
        try:
            specs = extraction.parse_repository_list(args.repos.read_text(encoding="utf-8"))
        except OSError as error:
            parser.error(f"no se puede leer {args.repos}: {error.strerror}")
        except (UnicodeDecodeError, extraction.ExtractionError) as error:
            parser.error(str(error))

        def progress(done: int, total: int, spec: extraction.RepositorySpec) -> None:
            _info(f"[{done}/{total}] {spec.name}: {spec.url}")

        _info(
            f"Clonando y analizando {len(specs)} repositorios "
            f"({min(extraction.PARALLEL_CLONES, len(specs))} a la vez)..."
        )
        token = os.environ.get("PLAGIO_TOKEN") or None
        result = extraction.extract_repositories(
            specs, args.nombre, token, progress, workers=args.procesos
        )

    _report_loading(result.submissions, result.errors)
    try:
        extraction.save(result, args.salida)
    except OSError as error:
        print(
            f"{parser.prog}: error: no se puede escribir {args.salida}: {error.strerror}",
            file=sys.stderr,
        )
        return 1
    if args.resumen is not None and not _write(args.resumen, extraction_summary(result)):
        return 1
    print(f"Extracción guardada en {args.salida.resolve()}")
    return 0 if result.submissions else 1


# plagio-comparar -----------------------------------------------------------------


def build_compare_parser() -> argparse.ArgumentParser:
    parser = _new_parser(
        "plagio-comparar",
        "Compara las entregas de una extracción siguiendo un plan de criterios y "
        "genera el reporte HTML.",
    )
    parser.add_argument_group("argumentos").add_argument(
        "extraccion", type=Path, help="JSON creado por plagio-extraer"
    )
    options = parser.add_argument_group("opciones")
    options.add_argument(
        "-o", "--salida", type=Path, required=True, metavar="RUTA", help="archivo HTML del reporte"
    )
    _add_plan_options(options)
    _add_default_plan_options(options)
    options.add_argument(
        "--nombre",
        default="",
        metavar="TEXTO",
        help="nombre del reporte en el resumen y el índice (por defecto, el de la extracción)",
    )
    options.add_argument("--resumen", type=Path, metavar="RUTA", help="resumen en Markdown")
    options.add_argument(
        "--metadatos", type=Path, metavar="RUTA", help="datos del reporte para el índice (JSON)"
    )
    options.add_argument(
        "--enlace",
        default="",
        metavar="URL",
        help="dirección del reporte publicado, para el resumen",
    )
    _help_option(options)
    return parser


def main_compare(argv: Sequence[str] | None = None) -> int:
    _tolerant_streams()
    parser = build_compare_parser()
    args = parser.parse_args(argv)
    plan = _plan_from_args(parser, args)
    try:
        loaded = extraction.load(args.extraccion)
    except extraction.ExtractionError as error:
        parser.error(str(error))

    name = loaded.name or args.extraccion.stem
    report_name = args.nombre.strip() or name
    _info(f"Extracción {name}: creada el {loaded.created}.")
    _report_loading(loaded.submissions, loaded.errors)
    result = _run(loaded.submissions, plan, args.procesos)

    html = render_report(result, loaded.errors, source=name, source_kind="Extracción")
    if not _write(args.salida, html):
        return 1
    if args.resumen is not None:
        text = markdown_summary(
            result,
            loaded.errors,
            title=f"Reporte de plagio — {report_name}",
            report_url=args.enlace,
        )
        if not _write(args.resumen, text):
            return 1
    if args.metadatos is not None:
        data = metadata(result, loaded.errors, name=report_name, created=loaded.created)
        if not _write(args.metadatos, json.dumps(data, ensure_ascii=False, indent=1) + "\n"):
            return 1
    print(f"Reporte guardado en {args.salida.resolve()}")
    return 0


# plagio-publicar -----------------------------------------------------------------


def build_publish_parser() -> argparse.ArgumentParser:
    parser = _new_parser(
        "plagio-publicar",
        "Copia un reporte a una copia local de la rama de resultados (rama resultados) y "
        "lo añade al índice de reportes.",
    )
    arguments = parser.add_argument_group("argumentos")
    arguments.add_argument("reporte", type=Path, help="archivo HTML del reporte")
    arguments.add_argument("sitio", type=Path, help="carpeta con la rama resultados")
    options = parser.add_argument_group("opciones")
    options.add_argument("--id", required=True, help="identificador del reporte (id del run)")
    options.add_argument(
        "--metadatos", type=Path, metavar="RUTA", help="JSON creado por plagio-comparar"
    )
    options.add_argument(
        "--extra",
        action="append",
        default=[],
        metavar="CLAVE=VALOR",
        help="dato adicional para el índice (repetible)",
    )
    _help_option(options)
    return parser


def main_publish(argv: Sequence[str] | None = None) -> int:
    _tolerant_streams()
    parser = build_publish_parser()
    args = parser.parse_args(argv)
    if not args.reporte.is_file():
        parser.error(f"no existe el reporte: {args.reporte}")
    entry: dict[str, Any] = {}
    if args.metadatos is not None:
        try:
            entry = json.loads(args.metadatos.read_text(encoding="utf-8"))
        except (OSError, ValueError) as error:
            parser.error(f"no se pueden leer los metadatos {args.metadatos}: {error}")
        if not isinstance(entry, dict):
            parser.error("los metadatos deben ser un objeto JSON")
    for item in args.extra:
        key, equals, value = item.partition("=")
        if not equals or not key:
            parser.error(f"--extra espera CLAVE=VALOR: {item!r}")
        entry[key] = value
    try:
        target = publish(args.reporte, args.sitio, args.id, entry)
    except (PublishError, OSError) as error:
        print(f"{parser.prog}: error: {error}", file=sys.stderr)
        return 1
    print(f"Reporte publicado en {target}")
    return 0


# Shared --------------------------------------------------------------------------


def _plan_from_args(parser: argparse.ArgumentParser, args: argparse.Namespace) -> Plan:
    if args.criterios is None:
        sigmas = DEFAULT_SIGMAS if args.desviaciones is None else args.desviaciones
        plan = default_plan(sigmas)
    else:
        if args.desviaciones is not None:
            parser.error("--desviaciones solo se usa sin --criterios (va dentro del plan)")
        plan = _read_plan(parser, args.criterios)
    if args.tamano_minimo is not None:
        plan = replace(plan, min_size=args.tamano_minimo)
    return plan


def _read_plan(parser: argparse.ArgumentParser, value: str) -> Plan:
    if value in PRESETS and not Path(value).exists():
        return PRESETS[value]
    try:
        data = json.loads(Path(value).read_text(encoding="utf-8"))
    except FileNotFoundError:
        parser.error(f"el plan {value} no es un archivo ni un preset ({', '.join(PRESETS)})")
    except OSError as error:
        parser.error(f"no se puede leer el plan {value}: {error.strerror}")
    except (UnicodeDecodeError, ValueError) as error:
        parser.error(f"el plan {value} no es JSON válido: {error}")
    try:
        return parse_plan(data)
    except PlanError as error:
        parser.error(f"plan no válido: {error}")


def _report_loading(submissions: Sequence[Submission], errors: Sequence[LoadError]) -> None:
    for error in errors:
        # A single-file submission is named after its file: no need to repeat it.
        inside = error.file and error.file != error.submission
        where = f"{error.submission}/{error.file}" if inside else error.submission
        _info(f"  aviso: {where}: {error.message}")
    units = sum(len(s.units) for s in submissions)
    _info(f"{_count(len(submissions), 'entrega', 'entregas')}, {units} unidades.")
    if len(submissions) < 2:
        _info("  aviso: hacen falta al menos 2 entregas para comparar.")


def _run(submissions: Sequence[Submission], plan: Plan, workers: int) -> PlanResult:
    start = time.perf_counter()
    result = run_plan(submissions, plan, _Progress(sys.stderr), workers)
    elapsed = time.perf_counter() - start
    _info(f"{_count(len(result.pairs), 'pareja', 'parejas')} en {elapsed:.1f} s.")
    for number, stage in enumerate(result.stages, start=1):
        title = CRITERIA[stage.stage.criterion].title
        threshold = "" if stage.threshold is None else f", umbral {stage.threshold * 100:.0f} %"
        _info(f"  etapa {number} ({title}{threshold}): {stage.before} → {stage.after} parejas.")
    if plan.filters:
        flagged = sum(pair.flagged for pair in result.pairs)
        _info(f"{_count(flagged, 'pareja supera', 'parejas superan')} todas las etapas.")
    return result


def _write(path: Path, text: str) -> bool:
    try:
        path.write_text(text, encoding="utf-8")
    except OSError as error:
        print(f"{PROG}: error: no se puede escribir {path}: {error.strerror}", file=sys.stderr)
        return False
    return True


def _tolerant_streams() -> None:
    for stream in (sys.stdout, sys.stderr):
        # Names of students and files may not fit the console encoding.
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(errors="replace")


def _default_output_name(folder: Path) -> str:
    name = folder.resolve().name
    return f"reporte-{name}.html" if name else "reporte.html"


class _Progress:
    """Rewrites one line with ``done/total`` on a terminal; silent otherwise."""

    def __init__(self, stream: TextIO) -> None:
        self._stream = stream
        self._enabled = stream.isatty()
        self._shown: tuple[str, int] | None = None

    def __call__(self, title: str, done: int, total: int) -> None:
        if not self._enabled:
            return
        percent = done * 100 // total
        if (title, percent) != self._shown or done == total:
            self._shown = (title, percent)
            end = "\n" if done == total else ""
            print(f"\r{title}: {done}/{total} ({percent} %)", end=end, file=self._stream)
            self._stream.flush()


def _info(message: str) -> None:
    print(message, file=sys.stderr)


def _count(count: int, singular: str, plural: str) -> str:
    return f"{count} {singular if count == 1 else plural}"


if __name__ == "__main__":
    raise SystemExit(main())
