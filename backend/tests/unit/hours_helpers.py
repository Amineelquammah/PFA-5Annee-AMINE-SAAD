"""Outils partagés par les tests de l'étape E4 : fausse sortie E3 dans un dossier temporaire."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

RUN_ID = "20261206T121825Z"
OSM_AS_OF = "2026-12-06T12:17:18Z"


def place(
    osm_id: int,
    opening_hours: str | None,
    *,
    category: str = "restaurant",
    status: str | None = None,
    alternatives: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Lieu au format de places.json (E3), réduit aux champs lus par E4."""
    source = f"osm:node/{osm_id}"
    batches = [{"batch": category, "retrieved_at": "2026-12-06T12:19:07+00:00",
                "osm_data_as_of": OSM_AS_OF}]  # fmt: skip
    if status is None:
        status = "missing" if opening_hours is None else "present"
    return {
        "place_id": source,
        "category": category,
        "name": {"display": f"Lieu {osm_id}"},
        "coordinates": {"lat": 31.63, "lon": -7.99},
        "attributes": {
            "opening_hours": {
                "tag": None if opening_hours is None else "opening_hours",
                "value": opening_hours if status == "present" else None,
                "raw": opening_hours,
                "status": status,
                "provenance": {"origin": "osm", "source": source, "collections": batches},
                "alternatives": alternatives or [],
            }
        },
        "sources": [{"ref": f"node/{osm_id}", "batches": batches, "role": "primary"}],
    }


def write_places(processed: Path, places: list[dict[str, Any]], run_id: str = RUN_ID) -> Path:
    path = processed / run_id / "clean" / "places.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    data = {"format_version": 1, "run_id": run_id, "count": len(places), "places": places}
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    return path


def sample_places() -> list[dict[str, Any]]:
    return [
        place(3, "Mo-Su 10:00-00:00"),
        place(1, "Tu-Su 10:00-17:30", category="museum"),
        place(2, None),
        place(4, "We-Mo"),
        place(5, "17:00+", category="cafe"),
        place(6, "12:00-15:00;19:30-23:00"),
        place(7, "foo"),
        place(8, "  ", status="invalid"),
    ]
