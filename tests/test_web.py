"""Checks on the web page (web/) that do not need a browser."""

import json
import re
from pathlib import Path

from plagio.criteria import CRITERIA
from plagio.plan import PRESETS, plan_to_json

WEB = Path(__file__).parent.parent / "web"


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
    assert not (WEB / "reportes").exists()  # The site keeps its reports there.
