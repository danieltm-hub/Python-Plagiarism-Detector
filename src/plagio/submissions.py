"""Loading the submissions of an input folder (decision D5).

Every direct child of the folder is a submission: a ``.py`` file on its own, or
a subfolder with all the ``.py`` files found under it. A file that cannot be
read or parsed is reported and left out without stopping the rest, and the
units of all the files of a submission are pooled together.
"""

from __future__ import annotations

import io
import os
import re
import tokenize
from collections.abc import Callable, Sequence
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass
from pathlib import Path

import libcst as cst

from plagio.builder import build_tree_from, parse_source
from plagio.dataflow import build_data_graphs
from plagio.units import DEFAULT_MIN_UNIT_SIZE, Unit, extract_units

# Folders never searched, besides hidden ones (names starting with a dot).
IGNORED_DIRS = frozenset(
    {"__pycache__", "venv", ".venv", "env", "site-packages", "dist-packages", "node_modules"}
)

# Subfolders of a Python installation or virtual environment, whatever its name
# (see _is_python_installation): the standard library, installed packages and
# launchers, never the student's code. Compared in lower case.
INSTALLATION_DIRS = frozenset(
    {"bin", "dlls", "include", "lib", "lib64", "libs", "scripts", "share", "tcl", "tools"}
)

# Interpreters that mark an installation: python.exe beside it on Windows,
# bin/python3 elsewhere.
_WINDOWS_INTERPRETER = re.compile(r"pythonw?(\d+(\.\d+)?)?\.exe", re.IGNORECASE)
_UNIX_INTERPRETER = re.compile(r"python(\d+(\.\d+)?)?")

# Noise in LibCST messages: "parser error: ... at byte range 28..40".
_PARSER_NOISE = re.compile(r"^parser error: | at byte range \d+\.\.\d+$")

# Errors that leave a single file out. Anything else is a bug and propagates.
_FILE_ERRORS = (cst.ParserSyntaxError, SyntaxError, UnicodeDecodeError, RecursionError, OSError)


@dataclass(frozen=True, slots=True)
class SourceFile:
    """A file of a submission that was parsed, kept for the report."""

    path: str  # Relative to the submission, with "/" separators.
    text: str


@dataclass(frozen=True, slots=True)
class Submission:
    """The work of one student: its parsed files and their pooled units."""

    name: str
    files: tuple[SourceFile, ...]
    units: tuple[Unit, ...]
    # Where it came from, for the report: a repository URL and its commit.
    origin: str = ""
    commit: str = ""


@dataclass(frozen=True, slots=True)
class LoadError:
    """A problem found while loading; ``file`` is empty when it concerns the whole submission."""

    submission: str
    file: str
    message: str


@dataclass(frozen=True, slots=True)
class LoadResult:
    """Submissions that can be compared, and what was left out and why."""

    submissions: tuple[Submission, ...]
    errors: tuple[LoadError, ...]


def load_submissions(
    folder: str | os.PathLike[str],
    min_unit_size: int = DEFAULT_MIN_UNIT_SIZE,
    workers: int = 1,
) -> LoadResult:
    """Load every submission in ``folder``, sorted by name.

    A submission without any file that can be parsed is left out and reported.
    With ``workers`` > 1 (0: one per CPU), submissions are parsed in that many
    processes. Raises ``NotADirectoryError`` if ``folder`` is not a folder.
    """
    root = Path(folder)
    if not root.is_dir():
        raise NotADirectoryError(f"no es una carpeta: {root}")

    tasks: list[tuple[str, Path, list[Path], int]] = []
    for entry in sorted(root.iterdir(), key=lambda path: (path.name.casefold(), path.name)):
        if _is_hidden_or_ignored(entry.name):
            continue
        if entry.is_dir():
            tasks.append((entry.name, entry, _python_files(entry), min_unit_size))
        elif entry.is_file() and _is_python_file(entry.name):
            tasks.append((entry.name, root, [entry], min_unit_size))

    submissions: list[Submission] = []
    errors: list[LoadError] = []
    for submission, found in parallel_map(_load_task, tasks, workers):
        errors.extend(found)
        if submission is not None:
            submissions.append(submission)
    return LoadResult(tuple(submissions), tuple(errors))


def load_folder(
    name: str, folder: Path, min_unit_size: int
) -> tuple[Submission | None, list[LoadError]]:
    """Load ``folder`` as one submission called ``name``, and the problems found.

    Plain arguments and results, so that it can run in another process.
    """
    return _load_task((name, folder, _python_files(folder), min_unit_size))


def parallel_map[T, R](function: Callable[[T], R], items: Sequence[T], workers: int) -> list[R]:
    """``[function(item) for item in items]``, in ``workers`` processes when > 1.

    ``workers`` 0 means one per CPU. ``function`` and the items must be
    picklable; results come back in the order of ``items``.
    """
    workers = min(workers or os.cpu_count() or 1, len(items))
    if workers <= 1:
        return [function(item) for item in items]
    with ProcessPoolExecutor(workers) as pool:
        return list(pool.map(function, items))


def _load_task(
    task: tuple[str, Path, list[Path], int],
) -> tuple[Submission | None, list[LoadError]]:
    name, base, paths, min_unit_size = task
    errors: list[LoadError] = []
    return _load_submission(name, base, paths, min_unit_size, errors), errors


def _load_submission(
    name: str, base: Path, paths: list[Path], min_unit_size: int, errors: list[LoadError]
) -> Submission | None:
    """Parse ``paths``, naming each file relative to ``base``."""
    if not paths:
        errors.append(LoadError(name, "", "no contiene archivos .py"))
        return None

    files: list[SourceFile] = []
    units: list[Unit] = []
    for path in paths:
        relative = path.relative_to(base).as_posix()
        try:
            text = _read_source(path)
            parsed = parse_source(text)
            tree = build_tree_from(parsed)
            graphs = build_data_graphs(parsed)
        except _FILE_ERRORS as error:
            errors.append(LoadError(name, relative, _describe(error)))
            continue
        files.append(SourceFile(relative, text))
        units.extend(extract_units(tree, relative, min_unit_size, graphs))

    if not files:
        errors.append(LoadError(name, "", "ningún archivo se pudo analizar; se excluye"))
        return None
    return Submission(name, tuple(files), tuple(units))


def _python_files(folder: Path) -> list[Path]:
    """``.py`` files under ``folder``, skipping ignored folders.

    In a Python installation only the installation subfolders are skipped: a
    virtual environment is often created in the root of the project, beside
    the student's code.

    The order is stable: by name, with the files of a folder before those of
    its subfolders.
    """
    found: list[Path] = []
    for directory, dirnames, filenames in folder.walk():
        installation = _is_python_installation(directory, dirnames, filenames)
        # Pruning in place keeps the walk out of environments and packages.
        dirnames[:] = sorted(
            d
            for d in dirnames
            if not _is_hidden_or_ignored(d)
            and not (installation and d.lower() in INSTALLATION_DIRS)
        )
        found.extend(directory / f for f in sorted(filenames) if _is_python_file(f))
    return found


def _is_hidden_or_ignored(name: str) -> bool:
    return name.startswith(".") or name in IGNORED_DIRS


def _is_python_installation(directory: Path, dirnames: list[str], filenames: list[str]) -> bool:
    """Whether ``directory`` holds a virtual environment or a bundled Python.

    It does if it has a ``pyvenv.cfg``, a ``python.exe`` or a ``bin/python3``,
    as venvs, the Windows installer and Unix builds leave them.
    """
    for name in filenames:
        if name.lower() == "pyvenv.cfg" or _WINDOWS_INTERPRETER.fullmatch(name):
            return True
    if "bin" not in dirnames:
        return False
    try:
        binaries = [entry.name for entry in (directory / "bin").iterdir()]
    except OSError:
        return False
    return any(_UNIX_INTERPRETER.fullmatch(name) for name in binaries)


def _is_python_file(name: str) -> bool:
    return name.endswith(".py") and not name.startswith(".")


def _read_source(path: Path) -> str:
    """Decode a file as Python does: encoding cookie or BOM, else UTF-8.

    The text is decoded here rather than inside LibCST so that the report
    shows exactly the code that was analysed.
    """
    data = path.read_bytes()
    # ``detect_encoding`` only rejects null bytes in the first two lines, and
    # only since Python 3.13; anywhere else LibCST would report them as a
    # syntax error. Checking the whole file gives the same answer everywhere.
    if b"\0" in data:
        raise SyntaxError("source code cannot contain null bytes")
    encoding, _ = tokenize.detect_encoding(io.BytesIO(data).readline)
    return data.decode(encoding)


def _describe(error: BaseException) -> str:
    """User-facing explanation of why a file was left out."""
    if isinstance(error, cst.ParserSyntaxError):
        return (
            f"error de sintaxis en la línea {error.editor_line}, "
            f"columna {error.editor_column}: {_PARSER_NOISE.sub('', error.message)}"
        )
    if isinstance(error, UnicodeDecodeError):
        return f"no se puede decodificar como {error.encoding} (byte {error.start})"
    if isinstance(error, SyntaxError):
        # Raised by ``tokenize.detect_encoding``: bad cookie, null bytes...
        return f"no se puede leer como código Python: {error.msg}"
    if isinstance(error, RecursionError):
        return "anidamiento demasiado profundo para analizarlo"
    if isinstance(error, OSError):
        return f"no se puede leer el archivo: {error.strerror or error}"
    return str(error)
