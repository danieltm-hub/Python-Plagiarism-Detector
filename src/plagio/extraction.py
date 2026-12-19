"""Extracting submissions from GitHub repositories, and saving them as JSON (D10).

An extraction holds, for every submission, its source files and its units
with their structural trees and data graphs: everything a comparison needs,
so that several plans can be tried without cloning again.
"""

from __future__ import annotations

import base64
import json
import os
import re
import subprocess
import tempfile
from collections.abc import Callable, Sequence
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor, as_completed
from contextlib import ExitStack
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from plagio.dataflow import DataGraph
from plagio.labels import Label
from plagio.submissions import LoadError, SourceFile, Submission, load_folder
from plagio.tree import Node
from plagio.units import Unit

FORMAT = "plagio-extraccion"
VERSION = 1
CLONE_TIMEOUT = 300  # Seconds per repository.
PARALLEL_CLONES = 8

# Only public HTTPS URLs of GitHub repositories: no other hosts, no paths
# inside the repository, no credentials in the URL.
_REPOSITORY = re.compile(
    r"^https://github\.com/(?P<owner>[A-Za-z0-9](?:[A-Za-z0-9-]{0,38}))/"
    r"(?P<repo>[A-Za-z0-9._-]{1,100}?)(?:\.git)?/?$"
)
# Names are only shown, never used as paths, but kept tame all the same.
_NAME = re.compile(r"^[\w@+-][\w .@+/-]{0,99}$")


class ExtractionError(ValueError):
    """Bad input for an extraction; the message is meant for the user."""


@dataclass(frozen=True, slots=True)
class RepositorySpec:
    name: str
    url: str


@dataclass(frozen=True, slots=True)
class Extraction:
    name: str
    created: str  # ISO 8601, UTC.
    submissions: tuple[Submission, ...]
    errors: tuple[LoadError, ...]


def parse_repository_list(text: str) -> list[RepositorySpec]:
    """One repository per line: ``URL`` or ``name URL``; ``#`` starts a comment.

    ``;`` also ends a line, since the *Run workflow* form of GitHub has a
    single-line box. Without a name, a submission is called ``owner/repo``.
    """
    specs: list[RepositorySpec] = []
    for number, raw in enumerate(re.split(r"\r\n|\r|\n|;", text), start=1):
        line = raw.split("#", 1)[0].strip()
        if not line:
            continue
        name, _, url = line.rpartition(" ")
        name, url = name.strip(), url.strip()
        match = _REPOSITORY.match(url)
        if match is None:
            raise ExtractionError(
                f"línea {number}: no es la URL de un repositorio de GitHub: {url!r} "
                "(se espera https://github.com/usuario/repositorio)"
            )
        if not name:
            name = f"{match['owner']}/{match['repo']}"
        elif not _NAME.match(name):
            raise ExtractionError(f"línea {number}: nombre no válido: {name!r}")
        specs.append(RepositorySpec(name, f"https://github.com/{match['owner']}/{match['repo']}"))

    seen: set[str] = set()
    for spec in specs:
        if spec.name in seen:
            raise ExtractionError(f"nombre de entrega repetido: {spec.name!r}")
        seen.add(spec.name)
    if not specs:
        raise ExtractionError("la lista de repositorios está vacía")
    return specs


def clone(url: str, destination: Path, token: str | None = None) -> str:
    """Shallow-clone ``url`` into ``destination`` and return the commit.

    A token, if given, goes in an HTTP header scoped to github.com and passed
    through the environment, so it appears neither in the URL nor in argv.
    Raises ``RuntimeError`` with git's message if the clone fails.
    """
    env = {**os.environ, "GIT_TERMINAL_PROMPT": "0"}
    if token:
        credentials = base64.b64encode(f"x-access-token:{token}".encode()).decode()
        env |= {
            "GIT_CONFIG_COUNT": "1",
            "GIT_CONFIG_KEY_0": "http.https://github.com/.extraheader",
            "GIT_CONFIG_VALUE_0": f"AUTHORIZATION: basic {credentials}",
        }
    command = ["git", "clone", "--depth", "1", "--quiet", "--no-tags", url, str(destination)]
    try:
        subprocess.run(
            command, env=env, check=True, capture_output=True, text=True, timeout=CLONE_TIMEOUT
        )
    except subprocess.TimeoutExpired:
        raise RuntimeError(f"tardó más de {CLONE_TIMEOUT} s") from None
    except subprocess.CalledProcessError as error:
        message = (error.stderr or "").strip().splitlines()
        raise RuntimeError(
            message[-1] if message else f"git terminó con {error.returncode}"
        ) from None
    commit = subprocess.run(
        ["git", "-C", str(destination), "rev-parse", "HEAD"],
        check=True,
        capture_output=True,
        text=True,
    )
    return commit.stdout.strip()


def extract_repositories(
    specs: Sequence[RepositorySpec],
    name: str = "",
    token: str | None = None,
    progress: Callable[[int, int, RepositorySpec], None] | None = None,
    cloner: Callable[[str, Path, str | None], str] | None = None,
    workers: int = 1,
) -> Extraction:
    """Clone and analyse every repository; failures become loading errors.

    ``PARALLEL_CLONES`` clones run at a time, since they mostly wait on the
    network. With ``workers`` > 1 (0: one per CPU), the analysis runs in that
    many processes. ``progress(done, total, spec)`` is called as each
    repository is finished; the results keep the order of ``specs``.
    """
    cloner = cloner or clone
    workers = workers or os.cpu_count() or 1
    with ExitStack() as stack:
        workdir = Path(stack.enter_context(tempfile.TemporaryDirectory(prefix="plagio-")))
        analysis = stack.enter_context(ProcessPoolExecutor(workers)) if workers > 1 else None
        clones = stack.enter_context(ThreadPoolExecutor(min(PARALLEL_CLONES, len(specs) or 1)))

        def fetch(number: int, spec: RepositorySpec) -> tuple[Submission | None, list[LoadError]]:
            folder = workdir / str(number)
            try:
                commit = cloner(spec.url, folder, token)
            except RuntimeError as error:
                return None, [LoadError(spec.name, "", f"no se pudo clonar: {error}")]
            # Units of every size are kept: each plan applies its own minimum.
            if analysis is None:
                submission, errors = load_folder(spec.name, folder, 1)
            else:
                submission, errors = analysis.submit(load_folder, spec.name, folder, 1).result()
            if submission is not None:
                submission = replace(submission, origin=spec.url, commit=commit)
            return submission, errors

        futures = {
            clones.submit(fetch, number, spec): spec for number, spec in enumerate(specs, start=1)
        }
        for done, future in enumerate(as_completed(futures), start=1):
            if progress is not None:
                progress(done, len(specs), futures[future])
        results = [future.result() for future in futures]

    submissions = [submission for submission, _ in results if submission is not None]
    errors = [error for _, found in results for error in found]
    return Extraction(name, _now(), tuple(submissions), tuple(errors))


def extract_folder(folder: Path, name: str = "", workers: int = 1) -> Extraction:
    """An extraction of a local folder of submissions (D5), for local use and tests."""
    from plagio.submissions import load_submissions

    loaded = load_submissions(folder, 1, workers)
    return Extraction(name or folder.resolve().name, _now(), loaded.submissions, loaded.errors)


def _now() -> str:
    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


# JSON ----------------------------------------------------------------------------


def save(extraction: Extraction, path: Path) -> None:
    path.write_text(
        json.dumps(to_json(extraction), ensure_ascii=False, separators=(",", ":")),
        encoding="utf-8",
    )


def load(path: Path) -> Extraction:
    """Read an extraction; raises ``ExtractionError`` if it is not one."""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as error:
        raise ExtractionError(f"no se puede leer la extracción {path}: {error}") from None
    return from_json(data)


def to_json(extraction: Extraction) -> dict[str, Any]:
    return {
        "formato": FORMAT,
        "version": VERSION,
        "nombre": extraction.name,
        "creado": extraction.created,
        "entregas": [_submission_to_json(s) for s in extraction.submissions],
        "errores": [
            {"entrega": e.submission, "archivo": e.file, "mensaje": e.message}
            for e in extraction.errors
        ],
    }


def from_json(data: Any) -> Extraction:
    if not isinstance(data, dict) or data.get("formato") != FORMAT:
        raise ExtractionError("el archivo no es una extracción de plagio")
    if data.get("version") != VERSION:
        raise ExtractionError(
            f"versión de extracción no admitida: {data.get('version')!r} (se espera {VERSION})"
        )
    try:
        return Extraction(
            name=data["nombre"],
            created=data["creado"],
            submissions=tuple(_submission_from_json(s) for s in data["entregas"]),
            errors=tuple(
                LoadError(e["entrega"], e["archivo"], e["mensaje"]) for e in data["errores"]
            ),
        )
    except (KeyError, TypeError, ValueError, IndexError) as error:
        raise ExtractionError(f"extracción mal formada: {error!r}") from None


def _submission_to_json(submission: Submission) -> dict[str, Any]:
    return {
        "nombre": submission.name,
        "origen": submission.origin,
        "commit": submission.commit,
        "archivos": [{"ruta": f.path, "texto": f.text} for f in submission.files],
        "unidades": [
            {
                "nombre": unit.name,
                "archivo": unit.file,
                "arbol": _tree_to_json(unit.tree),
                "grafo": {
                    "etiquetas": list(unit.graph.labels),
                    "lineas": list(unit.graph.lines),
                    "aristas": [list(edge) for edge in unit.graph.edges],
                },
            }
            for unit in submission.units
        ],
    }


def _submission_from_json(data: dict[str, Any]) -> Submission:
    units = tuple(
        Unit(
            unit["nombre"],
            unit["archivo"],
            _tree_from_json(unit["arbol"]),
            DataGraph(
                tuple(unit["grafo"]["etiquetas"]),
                tuple(unit["grafo"]["lineas"]),
                tuple((s, t) for s, t in unit["grafo"]["aristas"]),
            ),
        )
        for unit in data["unidades"]
    )
    return Submission(
        name=data["nombre"],
        files=tuple(SourceFile(f["ruta"], f["texto"]) for f in data["archivos"]),
        units=units,
        origin=data["origen"],
        commit=data["commit"],
    )


def _tree_to_json(node: Node) -> list[Any]:
    """``[label, start, end, name, children]``, recursively."""
    return [
        node.label.value,
        node.start_line,
        node.end_line,
        node.name,
        [_tree_to_json(child) for child in node.children],
    ]


def _tree_from_json(data: list[Any]) -> Node:
    label, start, end, name, children = data
    return Node(Label(label), start, end, [_tree_from_json(c) for c in children], name)
