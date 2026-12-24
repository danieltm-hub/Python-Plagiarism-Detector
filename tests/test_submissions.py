from pathlib import Path
from textwrap import dedent

import pytest

from plagio.similarity import compare
from plagio.submissions import load_submissions
from plagio.units import MODULE_UNIT_NAME

FIND = """
    def find(items, key):
        for i, item in enumerate(items):
            if item == key:
                return i
        return -1
"""

AREA = """
    def area(shapes):
        total = 0
        for s in shapes:
            if s.kind == "circle":
                total += 3.14 * s.r ** 2
            else:
                total += s.w * s.h
        return total
"""


def write(path: Path, content: str | bytes) -> None:
    """Write ``content`` as is: no newline translation, UTF-8 for text."""
    path.parent.mkdir(parents=True, exist_ok=True)
    if isinstance(content, str):
        content = dedent(content).encode("utf-8")
    path.write_bytes(content)


def by_name(result):
    return {submission.name: submission for submission in result.submissions}


def test_file_and_folder_submissions(tmp_path: Path) -> None:
    write(tmp_path / "bob.py", FIND)
    write(tmp_path / "Alice" / "main.py", AREA)
    write(tmp_path / "Alice" / "lib" / "search.py", FIND)

    result = load_submissions(tmp_path)

    assert result.errors == ()
    assert [s.name for s in result.submissions] == ["Alice", "bob.py"]
    alice, bob = result.submissions
    assert [f.path for f in alice.files] == ["main.py", "lib/search.py"]
    assert [f.path for f in bob.files] == ["bob.py"]
    assert [(u.file, u.name) for u in alice.units] == [
        ("main.py", "area"),
        ("lib/search.py", "find"),
    ]


def test_file_and_folder_with_the_same_stem_do_not_collide(tmp_path: Path) -> None:
    write(tmp_path / "ana.py", FIND)
    write(tmp_path / "ana" / "main.py", AREA)

    assert [s.name for s in load_submissions(tmp_path).submissions] == ["ana", "ana.py"]


def test_ignored_files_and_folders(tmp_path: Path) -> None:
    write(tmp_path / "notas.txt", "nada")
    write(tmp_path / ".oculto.py", FIND)
    write(tmp_path / ".git" / "hook.py", FIND)
    write(tmp_path / "__pycache__" / "x.py", FIND)
    write(tmp_path / "venv" / "x.py", FIND)
    ignored_dirs = [".hidden", "__pycache__", "venv", ".venv", "env"]
    ignored_dirs += ["site-packages", "dist-packages", "node_modules"]
    for ignored in ignored_dirs:
        write(tmp_path / "eva" / ignored / "x.py", FIND)
    write(tmp_path / "eva" / "sub" / ".oculto.py", FIND)
    write(tmp_path / "eva" / "README.md", "# no")
    write(tmp_path / "eva" / "tipos.pyi", "def f() -> int: ...")
    write(tmp_path / "eva" / "main.py", AREA)

    result = load_submissions(tmp_path)

    assert result.errors == ()
    assert [s.name for s in result.submissions] == ["eva"]
    assert [f.path for f in result.submissions[0].files] == ["main.py"]


def test_python_installations_are_skipped_whatever_their_name(tmp_path: Path) -> None:
    # As a Godot project with Python bundled for each platform leaves them.
    bundled = tmp_path / "eva" / "addons" / "pythonscript"
    write(bundled / "windows-64" / "python.exe", "")
    for folder in ["Lib", "Scripts", "tcl/tix8.4.3/pref", "DLLs"]:
        write(bundled / "windows-64" / folder / "x.py", FIND)
    write(bundled / "x11-64" / "bin" / "python3.8", "")
    for folder in ["lib/python3.8", "include/python3.8", "bin"]:
        write(bundled / "x11-64" / folder / "x.py", FIND)
    # A virtual environment with any name, created by venv on Windows.
    write(tmp_path / "eva" / "mi_entorno" / "pyvenv.cfg", "home = C:\\Python313")
    write(tmp_path / "eva" / "mi_entorno" / "Scripts" / "activate_this.py", FIND)
    write(tmp_path / "eva" / "python_logic" / "main.py", AREA)

    result = load_submissions(tmp_path)

    assert result.errors == ()
    assert [f.path for f in result.submissions[0].files] == ["python_logic/main.py"]


def test_environment_in_the_root_keeps_the_code_beside_it(tmp_path: Path) -> None:
    write(tmp_path / "eva" / "pyvenv.cfg", "home = /usr/bin")
    write(tmp_path / "eva" / "bin" / "python", "")
    write(tmp_path / "eva" / "bin" / "activate_this.py", FIND)
    write(tmp_path / "eva" / "lib" / "python3.13" / "site-packages" / "x.py", FIND)
    write(tmp_path / "eva" / "main.py", AREA)
    write(tmp_path / "eva" / "modelos" / "evento.py", FIND)

    files = load_submissions(tmp_path).submissions[0].files

    assert [f.path for f in files] == ["main.py", "modelos/evento.py"]


def test_lib_and_bin_of_a_project_without_python_inside_are_read(tmp_path: Path) -> None:
    write(tmp_path / "eva" / "bin" / "iniciar.py", AREA)
    write(tmp_path / "eva" / "lib" / "util.py", FIND)
    write(tmp_path / "eva" / "scripts" / "python_tools.py", FIND)

    files = load_submissions(tmp_path).submissions[0].files

    assert [f.path for f in files] == ["bin/iniciar.py", "lib/util.py", "scripts/python_tools.py"]


def test_folder_without_python_files_is_reported(tmp_path: Path) -> None:
    write(tmp_path / "datos" / "notas.txt", "nada")
    (tmp_path / "vacia").mkdir()
    write(tmp_path / "bob.py", FIND)

    result = load_submissions(tmp_path)

    assert [s.name for s in result.submissions] == ["bob.py"]
    assert [(e.submission, e.file, e.message) for e in result.errors] == [
        ("datos", "", "no contiene archivos .py"),
        ("vacia", "", "no contiene archivos .py"),
    ]


def test_syntax_error_leaves_out_only_that_file(tmp_path: Path) -> None:
    write(tmp_path / "eva" / "bueno.py", FIND)
    write(tmp_path / "eva" / "malo.py", "x = 1\ndef f(:\n    pass\n")

    result = load_submissions(tmp_path)

    (eva,) = result.submissions
    assert [f.path for f in eva.files] == ["bueno.py"]
    (error,) = result.errors
    assert (error.submission, error.file) == ("eva", "malo.py")
    assert error.message == (
        "error de sintaxis en la línea 2, columna 7: "
        "Expected a parameter or the end of the parameter list"
    )


def test_submission_without_parsable_files_is_left_out(tmp_path: Path) -> None:
    write(tmp_path / "python2.py", "print 'hola'\n")
    write(tmp_path / "bob.py", FIND)

    result = load_submissions(tmp_path)

    assert [s.name for s in result.submissions] == ["bob.py"]
    assert [(e.submission, e.file) for e in result.errors] == [
        ("python2.py", "python2.py"),
        ("python2.py", ""),
    ]
    assert "se excluye" in result.errors[1].message


def test_units_are_pooled_across_files(tmp_path: Path) -> None:
    # Moving a function to another file does not hide the copy.
    write(tmp_path / "original.py", FIND + AREA)
    write(tmp_path / "copia" / "a.py", AREA)
    write(tmp_path / "copia" / "b" / "c.py", FIND)

    submissions = by_name(load_submissions(tmp_path))
    comparison = compare(submissions["original.py"].units, submissions["copia"].units)

    assert comparison.similarity == 1.0
    assert comparison.coverage_a == comparison.coverage_b == 1.0


def test_module_unit_per_file(tmp_path: Path) -> None:
    script = """
        for line in open("data.txt"):
            if line:
                print(line)
    """
    write(tmp_path / "eva" / "uno.py", script)
    write(tmp_path / "eva" / "dos.py", script)

    (eva,) = load_submissions(tmp_path).submissions

    assert [(u.file, u.name) for u in eva.units] == [
        ("dos.py", MODULE_UNIT_NAME),
        ("uno.py", MODULE_UNIT_NAME),
    ]


def test_min_unit_size_is_passed_on(tmp_path: Path) -> None:
    write(tmp_path / "bob.py", FIND)  # find: FUNCTION -> LOOP -> CONDITIONAL -> RETURN, RETURN

    assert len(load_submissions(tmp_path).submissions[0].units) == 1
    assert load_submissions(tmp_path, min_unit_size=6).submissions[0].units == ()


def test_source_text_is_kept(tmp_path: Path) -> None:
    code = "def f(x):\r\n    return [y for y in x]\r\n"
    write(tmp_path / "bob.py", code.encode("utf-8"))

    (bob,) = load_submissions(tmp_path).submissions

    assert bob.files[0].text == code


def test_encodings(tmp_path: Path) -> None:
    write(tmp_path / "latin.py", "# -*- coding: latin-1 -*-\ns = 'año'\n".encode("latin-1"))
    write(tmp_path / "bom.py", "﻿s = 'año'\n".encode())

    submissions = by_name(load_submissions(tmp_path))

    assert submissions["latin.py"].files[0].text.endswith("s = 'año'\n")
    assert submissions["bom.py"].files[0].text == "s = 'año'\n"


@pytest.mark.parametrize(
    ("content", "message"),
    [
        (b"x = 1\ny = 2\ns = '\xff'\n", "no se puede decodificar como utf-8"),
        (b"# -*- coding: nope -*-\nx = 1\n", "no se puede leer como código Python"),
        (b"x = 1\x00\n", "no se puede leer como código Python"),
        # Past the lines that ``tokenize.detect_encoding`` inspects.
        (b"x = 1\ny = 2\nz = 3\x00\n", "no se puede leer como código Python"),
    ],
)
def test_unreadable_files_are_reported(tmp_path: Path, content: bytes, message: str) -> None:
    write(tmp_path / "eva" / "raro.py", content)
    write(tmp_path / "eva" / "bueno.py", FIND)

    result = load_submissions(tmp_path)

    assert [f.path for f in result.submissions[0].files] == ["bueno.py"]
    (error,) = result.errors
    assert error.file == "raro.py"
    assert error.message.startswith(message)


def test_loading_in_processes_gives_the_same_result(tmp_path: Path) -> None:
    write(tmp_path / "ana" / "main.py", FIND)
    write(tmp_path / "ana" / "roto.py", "def f(:\n")
    write(tmp_path / "bob.py", AREA)
    write(tmp_path / "eva" / "a.py", AREA)
    write(tmp_path / "eva" / "b" / "c.py", FIND)
    write(tmp_path / "vacia" / "notas.txt", "nada")

    def summary(result):
        return (
            [
                (s.name, s.files, [(u.name, u.file, u.tree.to_sexpr(), u.graph) for u in s.units])
                for s in result.submissions
            ],
            result.errors,
        )

    assert summary(load_submissions(tmp_path, workers=2)) == summary(load_submissions(tmp_path))


def test_input_must_be_a_folder(tmp_path: Path) -> None:
    write(tmp_path / "bob.py", FIND)

    with pytest.raises(NotADirectoryError):
        load_submissions(tmp_path / "bob.py")
    with pytest.raises(NotADirectoryError):
        load_submissions(tmp_path / "no-existe")
