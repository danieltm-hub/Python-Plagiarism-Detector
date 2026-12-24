import base64
import json
import shutil
import subprocess
import threading
from pathlib import Path

import pytest

from plagio import extraction
from plagio.extraction import (
    Extraction,
    ExtractionError,
    RepositorySpec,
    extract_folder,
    extract_repositories,
    parse_repository_list,
)

FIND = """\
def find(items, key):
    for i, item in enumerate(items):
        if item == key:
            return i
    return -1

LIMIT = 10
"""


def test_repository_list() -> None:
    specs = parse_repository_list(
        """
        # Tarea 3
        https://github.com/ana-dev/tarea3
        Bob Pérez https://github.com/bob/Tarea_3.git   # con .git
        carla https://github.com/carla/t3/

        """
    )

    assert specs == [
        RepositorySpec("ana-dev/tarea3", "https://github.com/ana-dev/tarea3"),
        RepositorySpec("Bob Pérez", "https://github.com/bob/Tarea_3"),
        RepositorySpec("carla", "https://github.com/carla/t3"),
    ]


def test_semicolons_separate_repositories_too() -> None:
    specs = parse_repository_list("ana https://github.com/a/x; https://github.com/b/y;")

    assert [s.name for s in specs] == ["ana", "b/y"]


@pytest.mark.parametrize(
    "url",
    [
        "http://github.com/ana/t3",
        "https://gitlab.com/ana/t3",
        "https://github.com/ana",
        "https://github.com/ana/t3/tree/main",
        "https://ana:secreto@github.com/ana/t3",
        "https://github.com.evil.io/ana/t3",
        "git@github.com:ana/t3.git",
        "https://github.com/-ana/t3",
        "https://github.com/ana/t3?x=1",
    ],
)
def test_only_github_repository_urls(url: str) -> None:
    with pytest.raises(ExtractionError, match="línea 1: no es la URL de un repositorio"):
        parse_repository_list(url)


@pytest.mark.parametrize(
    ("text", "message"),
    [
        ("", "la lista de repositorios está vacía"),
        ("# nada\n", "la lista de repositorios está vacía"),
        ("a https://github.com/a/x\na https://github.com/b/y", "nombre de entrega repetido: 'a'"),
        ("../a https://github.com/a/x", "línea 1: nombre no válido: '../a'"),
    ],
)
def test_bad_repository_lists(text: str, message: str) -> None:
    with pytest.raises(ExtractionError, match=message.replace(".", r"\.")):
        parse_repository_list(text)


def fake_cloner(contents: dict[str, dict[str, str]]):
    def clone(url: str, destination: Path, token: str | None) -> str:
        if url not in contents:
            raise RuntimeError("repository not found")
        for path, text in contents[url].items():
            (destination / path).parent.mkdir(parents=True, exist_ok=True)
            (destination / path).write_text(text, encoding="utf-8")
        return "c0ffee" + url[-1]

    return clone


@pytest.mark.parametrize("workers", [1, 2])
def test_extract_repositories(workers: int) -> None:
    specs = [
        RepositorySpec("ana", "https://github.com/ana/t1"),
        RepositorySpec("bob", "https://github.com/bob/t2"),
        RepositorySpec("eva", "https://github.com/eva/t3"),
    ]
    cloner = fake_cloner(
        {
            "https://github.com/ana/t1": {"main.py": FIND, "README.md": "# hola"},
            "https://github.com/bob/t2": {"src/a.py": FIND, ".venv/x.py": FIND},
        }
    )
    seen = []

    result = extract_repositories(
        specs, "tarea", None, lambda *a: seen.append(a), cloner, workers=workers
    )

    assert [s.name for s in result.submissions] == ["ana", "bob"]
    ana, bob = result.submissions
    assert (ana.origin, ana.commit) == ("https://github.com/ana/t1", "c0ffee1")
    assert [f.path for f in bob.files] == ["src/a.py"]
    # Units of every size are kept: the module unit has a single assignment.
    assert [u.name for u in ana.units] == ["<módulo>", "find"]
    assert [(e.submission, e.message) for e in result.errors] == [
        ("eva", "no se pudo clonar: repository not found")
    ]
    # Called as each repository is finished, in any order.
    assert [n for n, _, _ in seen] == [1, 2, 3]
    assert sorted(spec.name for _, _, spec in seen) == ["ana", "bob", "eva"]
    assert result.name == "tarea"


def test_repositories_are_cloned_at_the_same_time() -> None:
    specs = [RepositorySpec(f"r{k}", f"https://github.com/r/{k}") for k in range(3)]
    # Each clone waits for the other two: one at a time, it would time out.
    together = threading.Barrier(len(specs), timeout=10)

    def cloner(url: str, destination: Path, token: str | None) -> str:
        together.wait()
        destination.mkdir()
        (destination / "main.py").write_text(FIND, encoding="utf-8")
        return "c0ffee"

    result = extract_repositories(specs, cloner=cloner)

    assert [s.name for s in result.submissions] == ["r0", "r1", "r2"]


def test_round_trip_through_json(tmp_path: Path) -> None:
    folder = tmp_path / "entregas"
    folder.mkdir()
    (folder / "ana.py").write_text(FIND, encoding="utf-8")
    (folder / "rota.py").write_text("def (:\n", encoding="utf-8")
    original = extract_folder(folder)
    path = tmp_path / "e.json"

    extraction.save(original, path)
    loaded = extraction.load(path)

    assert (loaded.name, loaded.created, loaded.errors) == (
        original.name,
        original.created,
        original.errors,
    )
    (before,), (after,) = original.submissions, loaded.submissions
    assert (after.name, after.files, after.origin, after.commit) == (
        before.name,
        before.files,
        before.origin,
        before.commit,
    )
    for a, b in zip(before.units, after.units, strict=True):
        assert (a.name, a.file, a.size, a.graph) == (b.name, b.file, b.size, b.graph)
        # Nodes compare by identity: compare their shape and lines instead.
        assert a.tree.render() == b.tree.render()
        assert [(n.start_line, n.end_line, n.name) for n in a.tree.preorder()] == [
            (n.start_line, n.end_line, n.name) for n in b.tree.preorder()
        ]
    assert loaded.name == "entregas"
    assert loaded.errors  # The syntax error travels too.
    data = json.loads(path.read_text(encoding="utf-8"))
    assert (data["formato"], data["version"]) == ("plagio-extraccion", 1)


@pytest.mark.parametrize(
    ("content", "message"),
    [
        ("{", "no se puede leer la extracción"),
        ('{"formato": "otro"}', "el archivo no es una extracción de plagio"),
        ('{"formato": "plagio-extraccion", "version": 9}', "versión de extracción no admitida"),
        ('{"formato": "plagio-extraccion", "version": 1}', "extracción mal formada"),
    ],
)
def test_load_rejects_other_files(tmp_path: Path, content: str, message: str) -> None:
    path = tmp_path / "e.json"
    path.write_text(content, encoding="utf-8")

    with pytest.raises(ExtractionError, match=message):
        extraction.load(path)


def test_token_goes_in_an_environment_header(monkeypatch, tmp_path: Path) -> None:
    runs = []

    def run(command, **options):
        runs.append((command, options.get("env")))
        return subprocess.CompletedProcess(command, 0, stdout="abc123\n", stderr="")

    monkeypatch.setattr(subprocess, "run", run)

    commit = extraction.clone("https://github.com/ana/t1", tmp_path / "x", token="s3cr3t")

    assert commit == "abc123"
    (clone_command, env), _ = runs
    assert "s3cr3t" not in " ".join(clone_command)
    assert clone_command[:4] == ["git", "clone", "--depth", "1"]
    assert env["GIT_TERMINAL_PROMPT"] == "0"
    assert env["GIT_CONFIG_KEY_0"] == "http.https://github.com/.extraheader"
    header = env["GIT_CONFIG_VALUE_0"].removeprefix("AUTHORIZATION: basic ")
    assert base64.b64decode(header).decode() == "x-access-token:s3cr3t"


def test_clone_failure_keeps_the_last_line_of_git(monkeypatch, tmp_path: Path) -> None:
    def run(command, **options):
        raise subprocess.CalledProcessError(128, command, stderr="Cloning...\nfatal: not found\n")

    monkeypatch.setattr(subprocess, "run", run)

    with pytest.raises(RuntimeError, match="^fatal: not found$"):
        extraction.clone("https://github.com/ana/t1", tmp_path / "x")


@pytest.mark.skipif(shutil.which("git") is None, reason="git no está instalado")
def test_clone_a_real_repository(tmp_path: Path) -> None:
    source = tmp_path / "origen"
    source.mkdir()
    (source / "main.py").write_text(FIND, encoding="utf-8")
    git = ["git", "-C", str(source), "-c", "user.name=t", "-c", "user.email=t@example.com"]
    subprocess.run([*git, "init", "-q"], check=True)
    subprocess.run([*git, "add", "."], check=True)
    subprocess.run([*git, "commit", "-q", "-m", "x"], check=True)
    head = subprocess.run(
        [*git, "rev-parse", "HEAD"], check=True, capture_output=True, text=True
    ).stdout.strip()

    commit = extraction.clone(source.as_uri(), tmp_path / "copia")

    assert commit == head
    assert (tmp_path / "copia" / "main.py").read_text(encoding="utf-8") == FIND


def test_extraction_is_a_value() -> None:
    assert Extraction("a", "b", (), ()) == Extraction("a", "b", (), ())
