import io
import json
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

from plagio.cli import _Progress, main, main_compare, main_extract, main_publish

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
    assert "3 entregas, 6 unidades." in err  # Module units included.
    assert "3 parejas en" in err
    assert "  etapa 1 (Flujo de control, umbral " in err
    assert "0 parejas superan todas las etapas." in err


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
    assert "&gt; media + 1.5σ" in html
    # find and search have 5 nodes, parse has 6: only parse survives.
    assert '<tr><td>ana.py</td><td data-value="1">1</td><td data-value="0">0</td>' in html
    assert '<tr><td>eva</td><td data-value="1">1</td><td data-value="1">1</td>' in html


def test_plan_from_a_preset_or_a_file(course: Path, tmp_path: Path, capsys) -> None:
    output = tmp_path / "r.html"

    code, _, err = run(capsys, str(course), "-o", str(output), "--criterios", "datos-control")

    assert code == 0
    assert "etapa 2 (Flujo de control, umbral 70 %)" in err
    plan = tmp_path / "plan.json"
    plan.write_text(
        json.dumps({"etapas": [{"criterio": "datos-ged"}], "tamano_minimo": 2}), encoding="utf-8"
    )
    code, _, err = run(
        capsys, str(course), "-o", str(output), "--criterios", str(plan), "--procesos", "0"
    )
    assert code == 0
    assert "etapa 1 (Datos (edición aproximada)): 3 → 3 parejas." in err
    assert "Tamaño mínimo de unidad: 2" in output.read_text(encoding="utf-8")


@pytest.mark.parametrize(
    ("content", "message"),
    [
        ("{", "el plan plan.json no es JSON válido"),
        ('{"etapas": [{"criterio": "x"}]}', "plan no válido: criterio desconocido en la etapa 1"),
    ],
)
def test_bad_plans(
    course: Path, tmp_path: Path, monkeypatch, capsys, content: str, message: str
) -> None:
    monkeypatch.chdir(tmp_path)
    (tmp_path / "plan.json").write_text(content, encoding="utf-8")

    with pytest.raises(SystemExit) as exit_info:
        main([str(course), "--criterios", "plan.json"])

    assert exit_info.value.code == 2
    assert message in capsys.readouterr().err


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
        (["x", "--procesos", "-1"], "--procesos: debe ser 0 (todos los núcleos) o más: -1"),
        (
            ["x", "--criterios", "control", "--desviaciones", "1"],
            "--desviaciones solo se usa sin --criterios (va dentro del plan)",
        ),
        (
            ["x", "--criterios", "no-existe"],
            "el plan no-existe no es un archivo ni un preset (control, datos-control, datos, "
            "completo)",
        ),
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
    assert "--criterios PLAN" in out and "--procesos N" in out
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
        progress("Flujo de control", done, 200)
    progress("Datos", 1, 1)

    lines = terminal.getvalue().split("\r")[1:]
    # One update per percent from 0 to 100; the last one ends the line.
    assert len(lines) == 102
    assert lines[0] == "Flujo de control: 1/200 (0 %)"
    assert lines[100] == "Flujo de control: 200/200 (100 %)\n"
    assert lines[101] == "Datos: 1/1 (100 %)\n"


def test_progress_is_silent_when_not_a_terminal() -> None:
    stream = io.StringIO()

    _Progress(stream)("Flujo de control", 1, 1)

    assert stream.getvalue() == ""


def test_extract_compare_and_publish(course: Path, tmp_path: Path, capsys) -> None:
    extraction = tmp_path / "e.json"
    code, out, err = run_command(
        capsys, main_extract, "--carpeta", str(course), "-o", str(extraction), "--nombre", "tarea3"
    )
    assert code == 0
    assert out == f"Extracción guardada en {extraction.resolve()}\n"
    assert "3 entregas, 6 unidades." in err

    report, summary, meta = tmp_path / "r.html", tmp_path / "r.md", tmp_path / "m.json"
    code, out, err = run_command(
        capsys,
        main_compare,
        str(extraction),
        "-o",
        str(report),
        "--criterios",
        "completo",
        "--resumen",
        str(summary),
        "--metadatos",
        str(meta),
        "--enlace",
        "https://x.io/r/1/",
    )
    assert code == 0, err
    assert "Extracción tarea3: creada el " in err
    assert "Extracción <code>tarea3</code>" in report.read_text(encoding="utf-8")
    assert summary.read_text(encoding="utf-8").startswith("## Reporte de plagio — tarea3\n")
    assert "[Abrir el reporte](https://x.io/r/1/)" in summary.read_text(encoding="utf-8")
    data = json.loads(meta.read_text(encoding="utf-8"))
    assert data["entregas"] == 3
    assert data["nombre"] == "tarea3"  # Without --nombre, the one of the extraction.

    paths = ["-o", str(report), "--resumen", str(summary), "--metadatos", str(meta)]
    code, _, err = run_command(
        capsys, main_compare, str(extraction), *paths, "--nombre=-tarea3 completo"
    )
    assert code == 0, err
    assert summary.read_text(encoding="utf-8").startswith(
        "## Reporte de plagio — -tarea3 completo\n"
    )
    assert json.loads(meta.read_text(encoding="utf-8"))["nombre"] == "-tarea3 completo"
    assert "Extracción <code>tarea3</code>" in report.read_text(encoding="utf-8")

    site = tmp_path / "sitio"
    code, out, err = run_command(
        capsys,
        main_publish,
        str(report),
        str(site),
        "--id",
        "42",
        "--metadatos",
        str(meta),
        "--extra",
        "run=https://x/1",
    )
    assert code == 0, err
    assert (site / "reportes" / "42" / "index.html").is_file()
    (entry,) = json.loads((site / "reportes" / "indice.json").read_text(encoding="utf-8"))[
        "reportes"
    ]
    assert (
        entry["id"] == "42"
        and entry["nombre"] == "-tarea3 completo"
        and entry["run"] == "https://x/1"
    )


def test_extract_from_a_repository_list(tmp_path: Path, monkeypatch, capsys) -> None:
    folder = tmp_path / "repo"
    folder.mkdir()
    (folder / "main.py").write_text(FIND, encoding="utf-8")

    def clone(url: str, destination: Path, token: str | None) -> str:
        assert token == "abc"
        if "bob" in url:
            raise RuntimeError("fatal: repository not found")
        destination.mkdir()
        (destination / "main.py").write_text(FIND, encoding="utf-8")
        return "f" * 40

    monkeypatch.setattr("plagio.extraction.clone", clone)
    monkeypatch.setenv("PLAGIO_TOKEN", "abc")
    lista = tmp_path / "repos.txt"
    lista.write_text("ana https://github.com/ana/t\nhttps://github.com/bob/t\n", encoding="utf-8")

    code, _, err = run_command(
        capsys,
        main_extract,
        *("--repos", str(lista), "-o", str(tmp_path / "e.json"), "--procesos", "2"),
    )

    assert code == 0
    assert "Clonando y analizando 2 repositorios (2 a la vez)" in err
    # Progress comes as each clone finishes, in any order.
    assert re.search(r"\[[12]/2\] ana: https://github.com/ana/t", err)
    assert re.search(r"\[[12]/2\] bob/t: https://github.com/bob/t", err)
    assert "aviso: bob/t: no se pudo clonar: fatal: repository not found" in err
    data = json.loads((tmp_path / "e.json").read_text(encoding="utf-8"))
    assert [(s["nombre"], s["commit"]) for s in data["entregas"]] == [("ana", "f" * 40)]


@pytest.mark.parametrize(
    ("command", "argv", "message"),
    [
        (main_extract, ["-o", "e.json"], "uno de los argumentos --repos --carpeta es obligatorio"),
        (main_extract, ["--repos", "nada.txt", "-o", "e.json"], "no se puede leer nada.txt: "),
        (main_extract, ["--repos", "mala.txt", "-o", "e.json"], "línea 1: no es la URL"),
        (main_compare, ["e.json", "-o", "r.html"], "no se puede leer la extracción e.json"),
        (main_publish, ["r.html", "sitio", "--id", "1"], "no existe el reporte: r.html"),
    ],
)
def test_command_errors(command, argv, message, tmp_path: Path, monkeypatch, capsys) -> None:
    monkeypatch.chdir(tmp_path)
    (tmp_path / "mala.txt").write_text("https://gitlab.com/a/b\n", encoding="utf-8")

    with pytest.raises(SystemExit) as exit_info:
        command(argv)

    assert exit_info.value.code == 2
    assert message in capsys.readouterr().err


def test_publish_rejects_unsafe_ids(tmp_path: Path, capsys) -> None:
    report = tmp_path / "r.html"
    report.write_text("x", encoding="utf-8")

    code, _, err = run_command(capsys, main_publish, str(report), str(tmp_path), "--id", "../x")

    assert code == 1
    assert "identificador de reporte no válido" in err


def run_command(capsys, command, *argv: str) -> tuple[int, str, str]:
    code = command(list(argv))
    out, err = capsys.readouterr()
    return code, out, err
