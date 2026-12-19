import json
import re
from datetime import datetime
from textwrap import dedent

from plagio.analysis import PairResult, compare_all
from plagio.builder import build_tree
from plagio.report import render_report, split_lines, unit_ranges
from plagio.similarity import Comparison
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
    units = extract_units(build_tree(text), path)
    return Submission(name, (SourceFile(path, text),), tuple(units))


def render(submissions, pairs=None, errors=(), **options) -> str:
    if pairs is None:
        pairs = compare_all(submissions)
    return render_report(submissions, pairs, errors, generated_at=WHEN, **options)


def embedded_data(html: str) -> dict:
    match = re.search(r'<script type="application/json" id="datos">(.*?)</script>', html, re.S)
    assert match is not None
    return json.loads(match.group(1))


def fake_pairs(submissions, similarities) -> list[PairResult]:
    """Pairs in input order with the given similarity and no matches."""
    pairs = [(a, b) for k, a in enumerate(submissions) for b in submissions[k + 1 :]]
    assert len(pairs) == len(similarities)
    return [
        PairResult(a, b, Comparison(s, s, s, ()))
        for (a, b), s in zip(pairs, similarities, strict=True)
    ]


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


def test_ranking_rows_sorted_by_similarity() -> None:
    subs = [submission("ana", ORIGINAL), submission("eva", UNRELATED), submission("bob", DISGUISED)]

    html = render(subs)
    data = embedded_data(html)

    names = [
        (data["submissions"][p["a"]]["name"], data["submissions"][p["b"]]["name"])
        for p in data["pairs"]
    ]
    assert names[0] == ("ana", "bob")
    similarities = [p["similarity"] for p in data["pairs"]]
    assert similarities == sorted(similarities, reverse=True)
    rows = re.findall(r'<tr data-pair="(\d+)"', html)
    assert rows == ["0", "1", "2"]
    assert (
        '<td><a href="#pareja-0">ana</a></td><td>bob</td><td data-value="1.0000">100 %</td>' in html
    )


def test_embedded_matches_point_at_the_units() -> None:
    subs = [submission("ana", ORIGINAL), submission("bob", DISGUISED)]

    data = embedded_data(render(subs))

    (pair,) = data["pairs"]
    ana, bob = data["submissions"]
    matched = {(ana["units"][a]["name"], bob["units"][b]["name"]) for a, b, _ in pair["matches"]}
    assert matched == {("area", "compute"), ("find", "search")}
    assert ana["files"] == [
        {"path": "main.py", "lines": dedent(ORIGINAL).lstrip("\n").splitlines()}
    ]
    area = next(unit for unit in ana["units"] if unit["name"] == "area")
    assert area["ranges"] == [[1, 8]]
    assert area["file"] == 0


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


def test_outlier_pairs_are_highlighted() -> None:
    subs = [submission(name, ORIGINAL) for name in "abcde"]
    pairs = fake_pairs(subs, [1.0] + [0.3] * 9)

    html = render(subs, pairs)

    assert html.count('class="sospechosa"') == 1
    assert '<tr data-pair="0" class="sospechosa">' in html
    assert "37 % + 2 × 21 % = <strong>79 %</strong>. 1 pareja lo supera." in html
    # Coverages are fake copies of the similarity, so the same cells stand out.
    # Ranking: similarity and both coverages; summary: similarity and own coverage of a and b.
    assert html.count('<td data-value="1.0000" class="alta">') == 3 + 4


def test_threshold_warns_when_nothing_can_exceed_it() -> None:
    subs = [submission(name, ORIGINAL) for name in "abc"]

    html = render(subs, fake_pairs(subs, [1.0, 0.1, 0.1]))

    assert 'class="sospechosa"' not in html
    assert (
        "Con 3 parejas ninguna puede superarlo; hacen falta al menos 6 parejas (4 entregas)."
        in html
    )


def test_sigmas_appear_in_the_explanation() -> None:
    subs = [submission(name, ORIGINAL) for name in "abcde"]

    html = render(subs, fake_pairs(subs, [1.0] + [0.3] * 9), sigmas=1.5)

    assert "la media más 1.5 desviaciones típicas" in html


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
