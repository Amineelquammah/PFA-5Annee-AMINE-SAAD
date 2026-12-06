"""Écriture des sorties E3 : JSON déterministe (même entrée → mêmes octets), écritures atomiques.

data/processed/<run_id>/clean/
├── places.json       lieux nettoyés (avec provenance et sources)
├── rejected.json     éléments rejetés, avec motif
├── duplicates.json   groupes fusionnés et ambigus, avec critères
└── report.json       compteurs, empreintes des entrées, vérification de conservation
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from etl.extract.raw_store import atomic_write_bytes

OUTPUT_FORMAT_VERSION = 1
PLACES_FILE = "places.json"
REJECTED_FILE = "rejected.json"
DUPLICATES_FILE = "duplicates.json"
REPORT_FILE = "report.json"
OUTPUT_FILES = (PLACES_FILE, REJECTED_FILE, DUPLICATES_FILE, REPORT_FILE)


def to_json_bytes(data: Any) -> bytes:
    return (json.dumps(data, ensure_ascii=False, indent=2) + "\n").encode("utf-8")


def write_outputs(directory: Path, documents: dict[str, Any]) -> None:
    directory.mkdir(parents=True, exist_ok=True)
    for filename, data in documents.items():
        atomic_write_bytes(directory / filename, to_json_bytes(data))
