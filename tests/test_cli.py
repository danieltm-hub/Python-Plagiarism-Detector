import io
import os
import subprocess
import sys
from pathlib import Path

import pytest

from plagio.cli import _Progress, main

FIND = """\
def find(items, key):
    for i, item in enumerate(items):
        if item == key:
            return i
    return -1
"""

SEARCH = """\
def search(xs, target):
    for idx, x in enumerate(xs):
        if x == target:
            return idx
    return -1
"""

PARSE = """\
def parse(text):
    try:
        with open(text) as handle:
            return handle.read()
    except OSError:
        raise
"""


@pytest.fixture
def course(tmp_path: Path) -> Path:
    folder = tmp_path / "tarea3"
    folder.mkdir()
    (folder / "ana.py").write_text(FIND, encoding="utf-8")
    (folder / "bob.py").write_text(SEARCH, encoding="utf-8")
    (folder / "eva").mkdir()
    (folder / "eva" / "main.py").write_text(PARSE, encoding="utf-8")
    (folder / "fede.py").write_text("print 'hola'\n", encoding="utf-8")
    return folder


def run(capsys: pytest.CaptureFixture[str], *argv: str) -> tuple[int, str, str]:
    code = main(list(argv))
    out, err = capsys.readouterr()
    return code, out, err


def test_writes_the_report(course: Path, tmp_path: Path, capsys) -> None:
    output = tmp_path / "salida" / "r.html"
    output.parent.mkdir()

    code, out, err = run(capsys, str(course), "-o", str(output))

    assert code == 0
    assert out == f"Reporte guardado en {output.resolve()}\n"
    html = output.read_text(encoding="utf-8")
    assert "<title>Reporte de plagio — tarea3</title>" in html
    assert "ana.py" in html and "eva" in html
    assert "Cargando entregas de" in err
    assert "  aviso: fede.py: error de sintaxis en la línea 1" in err
    assert "  aviso: fede.py: ningún archivo se pudo analizar; se excluye" in err
    assert "3 entregas, 3 unidades." in err
    assert "3 parejas comparadas en" in err
    assert "0 parejas superan el umbral" in err


def test_default_output_is_named_after_the_folder(
    course: Path, tmp_path: Path, monkeypatch, capsys
) -> None:
    monkeypatch.chdir(tmp_path)

    code, out, _ = run(capsys, str(course))

    assert code == 0
    assert (tmp_path / "reporte-tarea3.html").is_file()
    assert out.strip().endswith("reporte-tarea3.html")


def test_default_output_for_the_current_folder(course: Path, monkeypatch, capsys) -> None:
    monkeypatch.chdir(course)

    assert run(capsys, ".")[0] == 0
    assert (course / "reporte-tarea3.html").is_file()


def test_options_reach_the_report(course: Path, tmp_path: Path, capsys) -> None:
    output = tmp_path / "r.html"

    run(capsys, str(course), "-o", str(output), "--desviaciones", "1.5", "--tamano-minimo", "6")

    html = output.read_text(encoding="utf-8")
    assert "la media más 1.5 desviaciones típicas" in html
    # find and search have 5 nodes, parse has 6: only parse survives.
    assert '<tr><td>ana.py</td><td data-value="1">1</td><td data-value="0">0</td>' in html
    assert '<tr><td>eva</td><td data-value="1">1</td><td data-value="1">1</td>' in html


def test_abrir_opens_the_browser(course: Path, tmp_path: Path, monkeypatch, capsys) -> None:
    opened = []
    monkeypatch.setattr("webbrowser.open", opened.append)
    output = tmp_path / "r.html"

    run(capsys, str(course), "-o", str(output), "--abrir")

    assert opened == [output.resolve().as_uri()]


def test_browser_is_not_opened_by_default(course: Path, tmp_path: Path, monkeypatch, capsys):
    opened = []
    monkeypatch.setattr("webbrowser.open", opened.append)

    run(capsys, str(course), "-o", str(tmp_path / "r.html"))

    assert opened == []


def test_fewer_than_two_submissions_still_writes_the_report(tmp_path: Path, capsys) -> None:
    folder = tmp_path / "sola"
    folder.mkdir()
    (folder / "ana.py").write_text(FIND, encoding="utf-8")
    output = tmp_path / "r.html"

    code, _, err = run(capsys, str(folder), "-o", str(output))

    assert code == 0
    assert "hacen falta al menos 2 entregas para comparar" in err
    assert "No hay parejas que comparar." in output.read_text(encoding="utf-8")


def test_write_failure_exits_with_1(course: Path, tmp_path: Path, capsys) -> None:
    code, out, err = run(capsys, str(course), "-o", str(tmp_path))  # A folder.

    assert code == 1
    assert out == ""
    assert "plagio: error: no se puede escribir" in err


@pytest.mark.parametrize(
    ("argv", "message"),
    [
        ([], "faltan argumentos obligatorios: carpeta"),
        (["x", "--zzz"], "argumentos no reconocidos: --zzz"),
        (["x", "-o"], "la opción -o/--salida necesita un valor"),
        (["x", "--desv", "1"], "argumentos no reconocidos: --desv 1"),
        (["x", "--desviaciones", "dos"], "--desviaciones: no es un número: 'dos'"),
        (["x", "--desviaciones", "-1"], "--desviaciones: debe ser mayor o igual que 0: -1"),
        (["x", "--desviaciones", "nan"], "--desviaciones: debe ser mayor o igual que 0: nan"),
        (["x", "--tamano-minimo", "2.5"], "--tamano-minimo: no es un número entero: '2.5'"),
        (["x", "--tamano-minimo", "0"], "--tamano-minimo: debe ser 1 o más: 0"),
        (["no-existe"], "no es una carpeta: no-existe"),
    ],
)
def test_invalid_arguments_exit_with_2_in_spanish(
    argv: list[str], message: str, tmp_path: Path, monkeypatch, capsys
) -> None:
    monkeypatch.chdir(tmp_path)
    (tmp_path / "x").mkdir()

    with pytest.raises(SystemExit) as exit_info:
        main(argv)

    assert exit_info.value.code == 2
    err = capsys.readouterr().err
    assert err.startswith("uso: plagio ")
    assert err.endswith(f"plagio: error: {message}\n")


@pytest.mark.parametrize("flag", ["-h", "--ayuda"])
def test_help_is_in_spanish(flag: str, capsys) -> None:
    with pytest.raises(SystemExit) as exit_info:
        main([flag])

    assert exit_info.value.code == 0
    out = capsys.readouterr().out
    assert out.startswith("uso: plagio ")
    assert "argumentos:" in out and "opciones:" in out
    assert "--desviaciones K" in out and "--tamano-minimo N" in out
    for english in ("usage:", "options:", "positional arguments", "show this help"):
        assert english not in out


def test_runs_as_a_module(course: Path, tmp_path: Path) -> None:
    output = tmp_path / "r.html"
    env = {**os.environ, "PYTHONIOENCODING": "utf-8"}

    result = subprocess.run(
        [sys.executable, "-m", "plagio", str(course), "-o", str(output)],
        capture_output=True,
        encoding="utf-8",
        env=env,
        check=False,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == f"Reporte guardado en {output.resolve()}"
    assert output.is_file()


class FakeTerminal(io.StringIO):
    def isatty(self) -> bool:
        return True


def test_progress_rewrites_one_line_on_a_terminal() -> None:
    terminal = FakeTerminal()
    progress = _Progress(terminal)

    for done in range(1, 201):
        progress(done, 200)

    lines = terminal.getvalue().split("\r")[1:]
    # One update per percent from 0 to 100; the last one ends the line.
    assert len(lines) == 101
    assert lines[0] == "Comparando parejas: 1/200 (0 %)"
    assert lines[-1] == "Comparando parejas: 200/200 (100 %)\n"


def test_progress_is_silent_when_not_a_terminal() -> None:
    stream = io.StringIO()

    _Progress(stream)(1, 1)

    assert stream.getvalue() == ""
