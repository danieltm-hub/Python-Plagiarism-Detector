"""Command line (decision D9): ``plagio <carpeta> [-o RUTA] [...]``.

Progress, loading errors and warnings go to stderr; the path of the report
goes to stdout, so that scripts can capture it.
"""

from __future__ import annotations

import argparse
import re
import sys
import time
import webbrowser
from collections.abc import Iterable, Sequence
from pathlib import Path
from typing import Any, NoReturn, TextIO

from plagio.analysis import DEFAULT_SIGMAS, compare_all, relative_threshold
from plagio.report import render_report
from plagio.submissions import load_submissions
from plagio.units import DEFAULT_MIN_UNIT_SIZE

PROG = "plagio"

# argparse only speaks English; these are the messages a user can trigger with
# the options defined here (allow_abbrev is off, so no "ambiguous option").
_TRANSLATIONS = [
    (r"the following arguments are required: (.+)", r"faltan argumentos obligatorios: \1"),
    (r"unrecognized arguments: (.+)", r"argumentos no reconocidos: \1"),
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


def build_parser() -> argparse.ArgumentParser:
    parser = _SpanishArgumentParser(
        prog=PROG,
        description=(
            "Detector de plagio para código Python. Compara entre sí las entregas de "
            "una carpeta y genera un reporte HTML."
        ),
        epilog=(
            "Cada elemento de la carpeta es una entrega: un archivo .py o una subcarpeta "
            "con todos sus .py."
        ),
        formatter_class=_SpanishHelpFormatter,
        add_help=False,
        allow_abbrev=False,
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
    options.add_argument(
        "--desviaciones",
        type=_non_negative_number,
        default=DEFAULT_SIGMAS,
        metavar="K",
        help=(
            "resalta las parejas cuya similitud supera la media más K desviaciones "
            f"típicas (por defecto, {DEFAULT_SIGMAS:g})"
        ),
    )
    options.add_argument(
        "--tamano-minimo",
        type=_positive_integer,
        default=DEFAULT_MIN_UNIT_SIZE,
        metavar="N",
        help=(
            "descarta las funciones y el código suelto con menos de N nodos "
            f"estructurales (por defecto, {DEFAULT_MIN_UNIT_SIZE})"
        ),
    )
    options.add_argument(
        "--abrir", action="store_true", help="abre el reporte en el navegador al terminar"
    )
    options.add_argument("-h", "--ayuda", action="help", help="muestra esta ayuda y termina")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        # Names of students and files may not fit the console encoding.
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(errors="replace")

    parser = build_parser()
    args = parser.parse_args(argv)
    folder: Path = args.carpeta
    if not folder.is_dir():
        parser.error(f"no es una carpeta: {folder}")
    output: Path = args.salida or Path(_default_output_name(folder))

    _info(f"Cargando entregas de {folder}...")
    loaded = load_submissions(folder, args.tamano_minimo)
    for error in loaded.errors:
        # A single-file submission is named after its file: no need to repeat it.
        inside = error.file and error.file != error.submission
        where = f"{error.submission}/{error.file}" if inside else error.submission
        _info(f"  aviso: {where}: {error.message}")
    units = sum(len(s.units) for s in loaded.submissions)
    _info(f"{_count(len(loaded.submissions), 'entrega', 'entregas')}, {units} unidades.")
    if len(loaded.submissions) < 2:
        _info("  aviso: hacen falta al menos 2 entregas para comparar.")

    start = time.perf_counter()
    pairs = compare_all(loaded.submissions, _Progress(sys.stderr))
    elapsed = time.perf_counter() - start
    _info(f"{_count(len(pairs), 'pareja comparada', 'parejas comparadas')} en {elapsed:.1f} s.")
    if pairs:
        threshold = relative_threshold((p.comparison.similarity for p in pairs), args.desviaciones)
        flagged = sum(threshold.exceeded_by(p.comparison.similarity) for p in pairs)
        _info(
            f"{_count(flagged, 'pareja supera', 'parejas superan')} el umbral "
            f"({threshold.value * 100:.0f} %)."
        )

    html = render_report(
        loaded.submissions,
        pairs,
        loaded.errors,
        source=folder.resolve().name or str(folder),
        sigmas=args.desviaciones,
    )
    try:
        output.write_text(html, encoding="utf-8")
    except OSError as error:
        print(f"{PROG}: error: no se puede escribir {output}: {error.strerror}", file=sys.stderr)
        return 1

    path = output.resolve()
    print(f"Reporte guardado en {path}")
    if args.abrir:
        webbrowser.open(path.as_uri())
    return 0


def _default_output_name(folder: Path) -> str:
    name = folder.resolve().name
    return f"reporte-{name}.html" if name else "reporte.html"


class _Progress:
    """Rewrites one line with ``done/total`` on a terminal; silent otherwise."""

    def __init__(self, stream: TextIO) -> None:
        self._stream = stream
        self._enabled = stream.isatty()
        self._shown = -1

    def __call__(self, done: int, total: int) -> None:
        if not self._enabled:
            return
        percent = done * 100 // total
        if percent != self._shown or done == total:
            self._shown = percent
            end = "\n" if done == total else ""
            print(f"\rComparando parejas: {done}/{total} ({percent} %)", end=end, file=self._stream)
            self._stream.flush()


def _info(message: str) -> None:
    print(message, file=sys.stderr)


def _count(count: int, singular: str, plural: str) -> str:
    return f"{count} {singular if count == 1 else plural}"


if __name__ == "__main__":
    raise SystemExit(main())
