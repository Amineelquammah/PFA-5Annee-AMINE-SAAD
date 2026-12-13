"""Outils partagés par les tests de l'étape E5 : fausses sorties E3/E4 dans un dossier temporaire.

Les enregistrements reprennent la structure réelle de clean/places.json, clean/duplicates.json et
hours/places_hours.json (collecte 20261206T121825Z), réduite aux champs utiles aux tests.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

RUN_ID = "20261206T121825Z"
OSM_AS_OF = "2026-12-06T12:17:18Z"

HOURS_BY_PARSE_STATUS = {
    "parsed": "osm_parsed",
    "parsed_with_corrections": "osm_parsed",
    "uninterpretable": "osm_unparsed",
    "invalid_syntax": "osm_unparsed",
    "missing": "unknown",
}


def ref(osm_id: int, osm_type: str = "node") -> str:
    """Référence OSM telle qu'elle apparaît dans duplicates.json et dans sources[].ref."""
    return f"{osm_type}/{osm_id}"


def pid(osm_id: int, osm_type: str = "node") -> str:
    """place_id tel qu'il apparaît dans places.json et places_hours.json."""
    return f"osm:{ref(osm_id, osm_type)}"


def _batches(category: str) -> list[dict[str, Any]]:
    return [{"batch": category, "retrieved_at": "2026-12-06T12:19:07+00:00",
             "osm_data_as_of": OSM_AS_OF}]  # fmt: skip


def clean_place(
    osm_id: int,
    *,
    category: str = "restaurant",
    osm_type: str = "node",
    merged: tuple[str, ...] = (),
) -> dict[str, Any]:
    """Lieu au format de clean/places.json (E3). `merged` : références absorbées par fusion."""
    place_ref = ref(osm_id, osm_type)
    sources = [{"ref": place_ref, "batches": _batches(category), "role": "primary", "tags": {}}]
    sources += [
        {"ref": other, "batches": _batches(category), "role": "merged", "tags": {}}
        for other in merged
    ]
    return {
        "place_id": pid(osm_id, osm_type),
        "category": category,
        "other_categories": [],
        "name": {"display": f"Lieu {osm_id}", "original": f"Lieu {osm_id}"},
        "name_alternatives": [],
        "coordinates": {"lat": 31.63, "lon": -7.99, "coord_source": "node"},
        "attributes": {"opening_hours": {"tag": None, "raw": None, "status": "missing"}},
        "tags": {"name": f"Lieu {osm_id}"},
        "tag_origins": {},
        "tag_conflicts": [],
        "sources": sources,
        "warnings": [],
    }


def hours_record(
    osm_id: int,
    *,
    category: str = "restaurant",
    osm_type: str = "node",
    parse_status: str = "missing",
    raw: str | None = None,
) -> dict[str, Any]:
    """Enregistrement au format de hours/places_hours.json (E4)."""
    return {
        "place_id": pid(osm_id, osm_type),
        "category": category,
        "name": f"Lieu {osm_id}",
        "coordinates": {"lat": 31.63, "lon": -7.99},
        "opening_hours": {
            "raw": raw,
            "parse_status": parse_status,
            "hours_status": HOURS_BY_PARSE_STATUS[parse_status],
            "reasons": [],
            "weekly": None,
            "timezone": "Africa/Casablanca",
        },
        "source_attribute": {"tag": None, "status": "missing", "alternatives": []},
    }


def group(outcome: str, members: list[str], primary: str | None = None) -> dict[str, Any]:
    """Groupe au format de clean/duplicates.json (membres « type/id », sans préfixe osm:)."""
    return {
        "outcome": outcome,
        "members": members,
        "primary": primary,
        "decided_by": "auto",
        "reasons": ["noms similaires"],
        "pairs": [{"members": members[:2], "outcome": outcome, "criteria": {"distance_m": 10.0}}],
    }


def places_document(places: list[dict[str, Any]], run_id: str = RUN_ID) -> dict[str, Any]:
    return {"format_version": 1, "run_id": run_id, "count": len(places), "places": places}


def duplicates_document(
    merged: list[dict[str, Any]], ambiguous: list[dict[str, Any]], run_id: str = RUN_ID
) -> dict[str, Any]:
    return {"format_version": 1, "run_id": run_id, "merged": merged, "ambiguous": ambiguous}


def sample_documents() -> dict[str, dict[str, Any]]:
    """Jeu cohérent : 5 lieux, 1 fusion (node/1 absorbe node/9), 2 groupes ambigus se chevauchant.

    Les horaires sont volontairement dans un autre ordre que les lieux (comme sur la collecte
    réelle) ; un lieu est en way, un autre est à la fois lieu retenu d'une fusion et membre ambigu.
    """
    clean = [
        clean_place(1, merged=(ref(9),)),
        clean_place(2),
        clean_place(3, category="museum"),
        clean_place(4, category="cafe"),
        clean_place(5, category="monument", osm_type="way"),
    ]
    hours = [
        hours_record(5, category="monument", osm_type="way"),
        hours_record(4, category="cafe", parse_status="parsed", raw="Mo-Su 08:00-20:00"),
        hours_record(3, category="museum", parse_status="uninterpretable", raw="sur rendez-vous"),
        hours_record(2),
        hours_record(1, parse_status="parsed_with_corrections", raw="Mo-Su 12:00-23:00"),
    ]
    return {
        "clean_places": places_document(clean),
        "duplicates": duplicates_document(
            merged=[group("merge", [ref(1), ref(9)], primary=ref(1))],
            ambiguous=[group("ambiguous", [ref(2), ref(1)]), group("ambiguous", [ref(2), ref(3)])],
        ),
        "places_hours": places_document(hours),
    }


INPUT_LOCATIONS = {
    "clean_places": ("clean", "places.json"),
    "duplicates": ("clean", "duplicates.json"),
    "places_hours": ("hours", "places_hours.json"),
}


def input_path(processed: Path, role: str, run_id: str = RUN_ID) -> Path:
    subdir, name = INPUT_LOCATIONS[role]
    return processed / run_id / subdir / name


def write_inputs(
    processed: Path,
    documents: dict[str, Any] | None = None,
    run_id: str = RUN_ID,
) -> dict[str, Path]:
    """Écrit les trois fichiers (ou ceux fournis) dans processed/<run_id>/ ; renvoie les chemins."""
    documents = sample_documents() if documents is None else documents
    paths = {}
    for role, data in documents.items():
        path = input_path(processed, role, run_id)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        paths[role] = path
    return paths
