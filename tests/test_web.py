"""Checks on the web page (web/) that do not need a browser."""

import json
import re
from pathlib import Path

from plagio.criteria import CRITERIA
from plagio.plan import PRESETS, plan_to_json

WEB = Path(__file__).parent.parent / "web"
WORKFLOWS = Path(__file__).parent.parent / ".github" / "workflows"


def test_presets_of_the_page_match_the_plan_module() -> None:
    script = (WEB / "app.js").read_text(encoding="utf-8")
    match = re.search(r"/\* presets \*/(.*?)/\* fin presets \*/", script, re.S)
    assert match is not None

    presets = json.loads(match.group(1))

    assert presets == {name: plan_to_json(plan) for name, plan in PRESETS.items()}


def test_page_knows_every_criterion() -> None:
    script = (WEB / "app.js").read_text(encoding="utf-8")

    for key, criterion in CRITERIA.items():
        assert f'"{key}": "{criterion.title}"' in script or f'{key}: "{criterion.title}"' in script


def test_every_button_of_the_page_does_something() -> None:
    html = (WEB / "index.html").read_text(encoding="utf-8")
    script = (WEB / "app.js").read_text(encoding="utf-8")
    buttons = re.findall(r'<button\b[^>]*\bid="([^"]+)"', html)

    assert len(buttons) == html.count("<button")
    for button in buttons:
        assert f'$("{button}").addEventListener("click", ' in script, button


def test_page_only_loads_its_own_files() -> None:
    html = (WEB / "index.html").read_text(encoding="utf-8")

    for name in re.findall(r'(?:src|href)="([^"#:]+)"', html):
        assert (WEB / name).is_file(), name
    assert "connect-src 'self' https://api.github.com" in html


def test_site_shares_no_results_and_suggests_no_repository() -> None:
    html = (WEB / "index.html").read_text(encoding="utf-8")
    script = (WEB / "app.js").read_text(encoding="utf-8")

    # Everything the page shows comes from the API, with the token of its user.
    assert script.count("fetch(") == 1
    assert "fetch(API + ruta" in script
    assert "location.hostname" not in script
    assert not (WEB / "reportes").exists()
    assert re.search(r'<input id="guardar" type="checkbox">', html)  # Not checked by default.


def test_reports_open_isolated_from_the_token() -> None:
    script = (WEB / "app.js").read_text(encoding="utf-8")
    viewer = (WEB / "visor.html").read_text(encoding="utf-8")

    sandbox = re.search(r'setAttribute\("sandbox", "([^"]+)"\)', script)
    assert sandbox is not None
    assert "allow-scripts" in sandbox.group(1).split()
    assert "allow-same-origin" not in sandbox.group(1).split()
    assert 'self.origin === "null"' in viewer  # Refuses to run without the sandbox.
    assert "default-src 'none'" in viewer
    assert "connect-src" not in viewer


def test_page_and_workflow_agree_on_the_results() -> None:
    script = (WEB / "app.js").read_text(encoding="utf-8")
    workflow = (WORKFLOWS / "comparar.yml").read_text(encoding="utf-8")
    publisher = (WORKFLOWS.parent / "scripts" / "publicar-rama.sh").read_text(encoding="utf-8")

    # The page looks for this input to tell apart outdated copies.
    assert "/^ {6}guardar:/m.test(flujo)" in script
    declared = set(re.findall(r"^ {6}(\w+):$", workflow.split("permissions:")[0], re.M))
    sent = script.split('await lanzar("comparar", {')[1].split("}, ")[0]
    assert set(re.findall(r"^ {6}(\w+)[:,]", sent, re.M)) | {"solicitud"} == declared
    # Every input is used; the name was once only in the title of the run.
    steps = workflow.split("jobs:")[1]
    for name in declared:
        assert f"inputs.{name} }}}}" in steps, name
    assert 'const RAMA_RESULTADOS = "resultados";' in script
    assert "rama=resultados" in publisher


def test_copies_do_not_run_the_automatic_workflows() -> None:
    original = "github.repository == 'danieltm-hub/Python-Plagiarism-Detector'"
    for name in ("ci.yml", "pagina.yml"):
        workflow = (WORKFLOWS / name).read_text(encoding="utf-8")
        jobs = workflow.split("jobs:")[1]
        assert jobs.count("runs-on:") == jobs.count(original), name
