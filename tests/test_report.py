import json
import re
from datetime import datetime
from textwrap import dedent

from conftest import tiny

from plagio.builder import build_tree, build_tree_from, parse_source
from plagio.dataflow import build_data_graphs
from plagio.pipeline import run_plan
from plagio.plan import Cutoff, Plan, Ranking, Stage, default_plan
from plagio.report import render_report, split_lines, unit_ranges
from plagio.submissions import LoadError, SourceFile, Submission
from plagio.units import MODULE_UNIT_NAME, extract_units

ORIGINAL = """
    def area(shapes):
        total = 0
        for s in shapes:
            if s.kind == "circle":
                total += 3.14 * s.r ** 2
            else:
                total += s.w * s.h
        return total

    def find(items, key):
        for i, item in enumerate(items):
            if item == key:
                return i
        return -1
"""

DISGUISED = """
    def search(xs, target):
        for idx, x in enumerate(xs):
            if x == target:
                return idx
        return -1

    def compute(figs):
        acc = 0
        for f in figs:
            if f.t == "circle":
                acc = acc + 3.14 * f.r * f.r
            else:
                acc = acc + f.w * f.h
        return acc
"""

UNRELATED = """
    def parse(text):
        try:
            with open(text) as handle:
                return handle.read()
        except OSError:
            raise
"""

WHEN = datetime(2026, 12, 19, 10, 30)


def submission(name: str, code: str, path: str = "main.py") -> Submission:
    text = dedent(code).lstrip("\n")
    parsed = parse_source(text)
    units = extract_units(build_tree_from(parsed), path, 1, build_data_graphs(parsed))
    return Submission(name, (SourceFile(path, text),), tuple(units))


def render(submissions, plan=None, errors=(), **options) -> str:
    result = run_plan(submissions, plan or default_plan())
    return render_report(result, errors, generated_at=WHEN, **options)


def embedded_data(html: str) -> dict:
    match = re.search(r'<script type="application/json" id="datos">(.*?)</script>', html, re.S)
    assert match is not None
    return json.loads(match.group(1))


def ten_pairs(scripted) -> list[Submission]:
    """Five submissions whose pair a-b stands out with control."""
    subs = [tiny(name) for name in "abcde"]
    table = {(a.name, b.name): 0.3 for k, a in enumerate(subs) for b in subs[k + 1 :]}
    table[("a", "b")] = 1.0
    scripted(control=table)
    return subs


def test_document_is_self_contained() -> None:
    html = render([submission("ana", ORIGINAL), submission("bob", DISGUISED)], source="entregas")

    assert html.startswith("<!DOCTYPE html>")
    assert '<html lang="es">' in html
    assert "<title>Reporte de plagio — entregas</title>" in html
    assert "Generado el 19/12/2026 10:30" in html
    assert "table.ordenable" in html  # CSS
    assert "function renderPair" in html  # JS
    assert "<link" not in html
    assert " src=" not in html
    assert "http" not in html


def test_ranking_rows_sorted_by_score() -> None:
    subs = [submission("ana", ORIGINAL), submission("eva", UNRELATED), submission("bob", DISGUISED)]

    html = render(subs)
    data = embedded_data(html)

    names = [
        (data["submissions"][p["a"]]["name"], data["submissions"][p["b"]]["name"])
        for p in data["pairs"]
    ]
    assert names[0] == ("ana", "bob")
    scores = [p["score"] for p in data["pairs"]]
    assert scores == sorted(scores, reverse=True)
    assert scores[0] == 1.0
    rows = re.findall(r'<tr data-pair="(\d+)"', html)
    assert rows == ["0", "1", "2"]
    assert (
        '<td><a href="#pareja-0">ana</a></td><td>bob</td><td data-value="1.0000">100\u00a0%</td>'
        '<td data-value="1.0000">100\u00a0%</td><td data-value="0">0/1</td>' in html
    )
    # With 3 pairs nobody can pass mean + 2σ, so nothing is highlighted.
    assert "Con 3 parejas ninguna puede superar media + 2σ" in html


def test_embedded_matches_point_at_the_units() -> None:
    subs = [submission("ana", ORIGINAL), submission("bob", DISGUISED)]

    every = Plan((Stage("datos-wl"), Stage("datos-ged"), Stage("control")), Ranking("control"))
    data = embedded_data(render(subs, every))

    (pair,) = data["pairs"]
    ana, bob = data["submissions"]
    assert [c["key"] for c in data["criteria"]] == ["datos-wl", "datos-ged", "control"]
    assert data["ranking"] == "control"
    for key in ("control", "datos-wl", "datos-ged"):
        matches = pair["comparisons"][key]["matches"]
        matched = {(ana["units"][a]["name"], bob["units"][b]["name"]) for a, b, _ in matches}
        assert matched == {("area", "compute"), ("find", "search")}, key
    assert ana["files"] == [
        {"path": "main.py", "lines": dedent(ORIGINAL).lstrip("\n").splitlines()}
    ]
    area = next(unit for unit in ana["units"] if unit["name"] == "area")
    assert area["ranges"] == [[1, 8]]
    assert area["file"] == 0
    assert area["sizes"] == {"datos-wl": 7, "datos-ged": 7, "control": 5}
    # The module unit has no structures nor statements: too small everywhere.
    assert ana["units"][0]["name"] == MODULE_UNIT_NAME
    assert 0 not in ana["eligible"]["control"]
    assert ana["eligible"]["datos-wl"] == [1, 2]


def test_code_and_names_are_escaped() -> None:
    hostile = 'def f():\n    return "</script><script>alert(1)</script><!--"\n'
    subs = [submission("<b>ana</b>", hostile), submission("bob", hostile)]

    html = render(subs, errors=[LoadError("<i>x</i>", "a&b.py", "<roto>")])

    assert "<script>alert(1)" not in html
    assert "<!--" not in html
    assert "<b>ana</b>" not in html
    assert "&lt;b&gt;ana&lt;/b&gt;" in html
    assert "&lt;i&gt;x&lt;/i&gt;</td><td>a&amp;b.py</td><td>&lt;roto&gt;" in html
    data = embedded_data(html)
    assert data["submissions"][0]["name"] == "<b>ana</b>"
    assert data["submissions"][0]["files"][0]["lines"][1] == (
        '    return "</script><script>alert(1)</script><!--"'
    )


def test_pairs_that_pass_every_stage_are_highlighted(scripted) -> None:
    html = render(ten_pairs(scripted))

    assert html.count('class="sospechosa"') == 1
    assert '<tr data-pair="0" class="sospechosa">' in html
    assert (
        "Etapa 1: <strong>Flujo de control</strong>, similitud, &gt; media + 2σ "
        "(37\u00a0% + 2 × 21\u00a0% = 79\u00a0%): 10 → <strong>1</strong> parejas."
    ) in html
    assert (
        "Se resaltan las parejas que superan todas las etapas: <strong>1 pareja</strong>." in html
    )
    # Ranking: score and control; summary: score for a and b.
    assert html.count('<td data-value="1.0000" class="alta">') == 1 + 2


def test_relative_cutoff_warns_when_nothing_can_pass_it(scripted) -> None:
    subs = [tiny(name) for name in "abc"]
    scripted(control={("a", "b"): 1.0, ("a", "c"): 0.1, ("b", "c"): 0.1})

    html = render(subs)

    assert 'class="sospechosa"' not in html
    assert (
        "Con 3 parejas ninguna puede superar media + 2σ; hacen falta al menos 6 parejas "
        "(4 entregas)." in html
    )


def test_cascade_shows_every_stage_and_pairs_left_behind(scripted) -> None:
    subs = [tiny(name) for name in "abc"]
    scripted(
        **{"datos-wl": {("a", "b"): 0.9, ("a", "c"): 0.6, ("b", "c"): 0.1}},
        control={("a", "b"): 0.4, ("a", "c"): 0.8},
    )
    plan = Plan(
        (
            Stage("datos-wl", cutoff=Cutoff("absoluto", 0.5)),
            Stage("control", "cobertura", Cutoff("mejores", 1)),
        ),
        Ranking("ponderado", weights={"control": 3, "datos-wl": 1}),
    )

    html = render(subs, plan)

    assert "≥ 50\u00a0%: 3 → <strong>2</strong> parejas." in html
    assert "Etapa 2: <strong>Flujo de control</strong>, cobertura (la mayor de las dos), " in html
    assert "las 1 mejores (la última, 80\u00a0%): 2 → <strong>1</strong> parejas." in html
    assert (
        "Orden final: media ponderada de la similitud: Flujo de control 75\u00a0%, "
        "Datos (Weisfeiler–Lehman) 25\u00a0%." in html
    )
    headers = re.findall(r'<th data-type="num"[^>]*>([^<]+)</th>', html)
    assert headers[:5] == [
        "#",
        "Puntuación",
        "Datos (Weisfeiler–Lehman)",
        "Flujo de control",
        "Etapas",
    ]
    # b-c fell at the first stage: no control comparison, no score.
    row = re.search(r'<tr data-pair="2">(.*?)</tr>', html).group(1)
    assert row.endswith(
        '<td data-value="-1">—</td><td data-value="0.1000">10\u00a0%</td>'
        '<td data-value="-1">—</td><td data-value="0">0/2</td>'
    )
    data = embedded_data(html)
    assert set(data["pairs"][2]["comparisons"]) == {"datos-wl"}
    assert data["pairs"][2]["score"] is None


def test_without_cutoffs_nothing_is_highlighted(scripted) -> None:
    subs = ten_pairs(scripted)

    html = render(subs, Plan((Stage("control"),), Ranking("control")))

    assert 'class="sospechosa"' not in html
    assert "Ninguna etapa filtra, así que no se resalta ninguna pareja." in html


def test_summary_links_each_submission_to_its_closest_pair() -> None:
    subs = [submission("ana", ORIGINAL), submission("eva", UNRELATED), submission("bob", DISGUISED)]

    html = render(subs)
    summary = html[html.index('<section id="entregas">') :]

    # Pair 0 is ana/bob; eva's closest is pair 1, the next in the ranking.
    counts = '<td data-value="1">1</td><td data-value="2">2</td>'
    assert f'<tr><td>ana</td>{counts}<td><a href="#pareja-0">bob</a>' in summary
    assert f'<tr><td>bob</td>{counts}<td><a href="#pareja-0">ana</a>' in summary
    counts = '<td data-value="1">1</td><td data-value="1">1</td>'
    assert f'<tr><td>eva</td>{counts}<td><a href="#pareja-1">' in summary
    assert '<th data-type="text">Origen</th>' not in summary


def test_origin_of_extracted_submissions() -> None:
    ana = submission("ana", ORIGINAL)
    ana = Submission(ana.name, ana.files, ana.units, "https://github.com/ana/t3", "0123456789")
    subs = [ana, submission("bob", DISGUISED)]

    html = render(subs, source="tarea", source_kind="Extracción")

    assert "Extracción <code>tarea</code>" in html
    assert (
        '<td><a href="https://github.com/ana/t3" rel="noreferrer">https://github.com/ana/t3</a>'
        " <code>0123456</code></td>" in html
    )
    assert embedded_data(html)["submissions"][0]["origin"] == "https://github.com/ana/t3"


def test_errors_section_only_when_there_are_errors() -> None:
    subs = [submission("ana", ORIGINAL), submission("bob", DISGUISED)]

    assert 'id="errores"' not in render(subs)
    html = render(subs, errors=[LoadError("eva", "", "no contiene archivos .py")])
    assert 'id="errores"' in html
    assert "<td>eva</td><td>(toda la entrega)</td><td>no contiene archivos .py</td>" in html
    assert "1 error de carga" in html


def test_single_submission_has_no_pairs() -> None:
    html = render([submission("ana", ORIGINAL)])

    assert "No hay parejas que comparar." in html
    assert 'id="parejas"' not in html
    assert "1 entrega · 0 parejas" in html
    assert embedded_data(html)["pairs"] == []
    assert '<td><a href="#' not in html


def test_split_lines_follows_python_line_breaks() -> None:
    assert split_lines("a\r\nb\x0cc\rd\n") == ["a", "b\x0cc", "d"]
    assert split_lines("a\n\n") == ["a", ""]
    assert split_lines("a") == ["a"]
    assert split_lines("") == []


def test_unit_ranges() -> None:
    code = dedent(
        """\
        import os

        for x in range(3):
            print(x)

        class Config:
            if os.name == "nt":
                sep = "\\\\"
            def load(self):
                for key in os.environ:
                    return key

        while True:
            break
        """
    )
    module, method = extract_units(build_tree(code))

    assert module.name == MODULE_UNIT_NAME
    assert unit_ranges(module) == [[3, 4], [6, 8], [13, 14]]
    assert method.name == "Config.load"
    assert unit_ranges(method) == [[9, 11]]
