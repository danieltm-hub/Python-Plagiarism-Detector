"""Placing a report in the results branch of a repository (decision D15).

The site is a checkout of the ``resultados`` branch. Every report goes to
``reportes/<id>/index.html`` and gets an entry, newest first, in
``reportes/indice.json``, which the web page reads with the token of its owner.
"""

from __future__ import annotations

import json
import re
import shutil
from pathlib import Path
from typing import Any

INDEX = "indice.json"
REPORTS = "reportes"
_ID = re.compile(r"^[A-Za-z0-9_-]{1,64}$")


class PublishError(ValueError):
    pass


def publish(report: Path, site: Path, report_id: str, entry: dict[str, Any]) -> Path:
    """Copy ``report`` into the site and record ``entry`` in the index.

    Publishing the same id again replaces its report and its entry. Returns
    the path of the report inside the site.
    """
    if not _ID.match(report_id):
        raise PublishError(f"identificador de reporte no válido: {report_id!r}")
    folder = site / REPORTS / report_id
    folder.mkdir(parents=True, exist_ok=True)
    target = folder / "index.html"
    shutil.copyfile(report, target)

    index_path = site / REPORTS / INDEX
    entries = [e for e in read_index(index_path) if e.get("id") != report_id]
    entries.insert(0, {"id": report_id, "ruta": f"{REPORTS}/{report_id}/", **entry})
    index_path.write_text(
        json.dumps({"reportes": entries}, ensure_ascii=False, indent=1) + "\n", encoding="utf-8"
    )
    return target


def read_index(path: Path) -> list[dict[str, Any]]:
    """Entries of an index; a missing or damaged index counts as empty."""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    entries = data.get("reportes") if isinstance(data, dict) else None
    if not isinstance(entries, list):
        return []
    return [entry for entry in entries if isinstance(entry, dict)]
