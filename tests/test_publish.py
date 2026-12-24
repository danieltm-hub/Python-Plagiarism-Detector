import json
from pathlib import Path

import pytest

from plagio.publish import PublishError, publish, read_index


def test_publish_copies_the_report_and_indexes_it(tmp_path: Path) -> None:
    report = tmp_path / "r.html"
    report.write_text("<html>uno</html>", encoding="utf-8")
    site = tmp_path / "sitio"

    target = publish(report, site, "101", {"nombre": "tarea 1"})
    report.write_text("<html>dos</html>", encoding="utf-8")
    publish(report, site, "102", {"nombre": "tarea 2"})

    assert target == site / "reportes" / "101" / "index.html"
    assert target.read_text(encoding="utf-8") == "<html>uno</html>"
    assert read_index(site / "reportes" / "indice.json") == [
        {"id": "102", "ruta": "reportes/102/", "nombre": "tarea 2"},
        {"id": "101", "ruta": "reportes/101/", "nombre": "tarea 1"},
    ]


def test_publishing_again_replaces_the_entry(tmp_path: Path) -> None:
    report = tmp_path / "r.html"
    report.write_text("x", encoding="utf-8")

    publish(report, tmp_path, "7", {"nombre": "antes"})
    publish(report, tmp_path, "8", {})
    publish(report, tmp_path, "7", {"nombre": "después"})

    entries = read_index(tmp_path / "reportes" / "indice.json")
    assert [(e["id"], e.get("nombre")) for e in entries] == [("7", "después"), ("8", None)]


@pytest.mark.parametrize("report_id", ["", "../x", "a/b", "x" * 65, "id con espacios"])
def test_ids_cannot_escape_the_folder(tmp_path: Path, report_id: str) -> None:
    report = tmp_path / "r.html"
    report.write_text("x", encoding="utf-8")

    with pytest.raises(PublishError):
        publish(report, tmp_path / "sitio", report_id, {})


@pytest.mark.parametrize("content", ["", "{", "[]", '{"reportes": {}}'])
def test_a_damaged_index_counts_as_empty(tmp_path: Path, content: str) -> None:
    index = tmp_path / "indice.json"
    index.write_text(content, encoding="utf-8")

    assert read_index(index) == []
    assert read_index(tmp_path / "no-existe.json") == []


def test_index_is_readable_json(tmp_path: Path) -> None:
    report = tmp_path / "r.html"
    report.write_text("x", encoding="utf-8")

    publish(report, tmp_path, "1", {"nombre": "Pérez"})

    text = (tmp_path / "reportes" / "indice.json").read_text(encoding="utf-8")
    assert "Pérez" in text
    assert json.loads(text)["reportes"][0]["nombre"] == "Pérez"
