"""Outils partagés par les tests de l'étape E3 (aucun réseau, aucune base de données)."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from functools import cache
from pathlib import Path
from types import MappingProxyType
from typing import Any

from etl.extract.overpass_client import OverpassResponse
from etl.extract.raw_store import RawRun
from etl.settings import DEFAULT_CONFIG_DIR, BBox, DedupSettings, EtlConfig, load_etl_config
from etl.transform.provenance import BatchRef, SourceRef
from etl.transform.validate import Candidate, RawEntry, Rejection, validate_entry

BBOX = BBox(south=31.54, west=-8.09, north=31.72, east=-7.88)
LAT, LON = 31.63, -7.99
NOW = datetime(2026, 12, 6, 9, 15, 0, tzinfo=UTC)
QUERY_HASH = "a" * 64
METERS_PER_DEGREE_LAT = 111_195.08  # rayon moyen 6 371 008,8 m

CATEGORY_TAGS: dict[str, dict[str, str]] = {
    "museum": {"tourism": "museum"},
    "religious_site": {"amenity": "place_of_worship", "historic": "yes"},
    "hammam_spa": {"amenity": "public_bath"},
    "monument": {"historic": "monument"},
    "garden_park": {"leisure": "garden"},
    "square_viewpoint": {"place": "square"},
    "souk_craft": {"amenity": "marketplace"},
    "restaurant": {"amenity": "restaurant"},
    "cafe": {"amenity": "cafe"},
}

DEDUP = DedupSettings(max_distance_m=50, min_name_similarity=0.85, require_same_category=True)


@cache
def default_config() -> EtlConfig:
    return load_etl_config(DEFAULT_CONFIG_DIR)


def priorities() -> dict[str, int]:
    return {c.code: c.priority for c in default_config().categories.categories}


def north_of(meters: float, lat: float = LAT) -> float:
    """Latitude située `meters` mètres au nord."""
    return lat + meters / METERS_PER_DEGREE_LAT


# ---------------------------------------------------------------------------
# Éléments OSM bruts
# ---------------------------------------------------------------------------


def osm_node(osm_id: int, lat: float = LAT, lon: float = LON, **tags: str) -> dict[str, Any]:
    return {"type": "node", "id": osm_id, "lat": lat, "lon": lon, "tags": tags}


def osm_way(osm_id: int, lat: float = LAT, lon: float = LON, **tags: str) -> dict[str, Any]:
    return {"type": "way", "id": osm_id, "center": {"lat": lat, "lon": lon}, "tags": tags}


def place_tags(category: str, name: str | None, **extra: str) -> dict[str, str]:
    tags = dict(CATEGORY_TAGS[category])
    if name is not None:
        tags["name"] = name
    tags.update(extra)
    return tags


def response(elements: list[dict[str, Any]], osm_base: str) -> OverpassResponse:
    payload = {
        "version": 0.6,
        "generator": "test",
        "osm3s": {"timestamp_osm_base": osm_base, "copyright": "ODbL"},
        "elements": elements,
    }
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    return OverpassResponse("https://overpass.test/api/interpreter", body, payload)


def make_raw_run(
    raw_dir: Path,
    batches: dict[str, list[dict[str, Any]]],
    *,
    now: datetime = NOW,
) -> RawRun:
    """Collecte brute de test ; le lot n° i a des dates propres (i minutes plus tard)."""
    run = RawRun.create(
        raw_dir,
        area_name="Marrakech",
        bbox=BBOX,
        config_sha256="c" * 64,
        categories=list(batches),
        now=now,
    )
    for minute, (category, elements) in enumerate(batches.items()):
        fetched = now.replace(minute=now.minute + minute)
        osm_base = f"2026-12-06T08:{50 + minute:02d}:00Z"
        run.save_batch(category, response(elements, osm_base), QUERY_HASH, fetched)
    return run


# ---------------------------------------------------------------------------
# Candidats prêts à dédoublonner
# ---------------------------------------------------------------------------


def batch_ref(category: str, minute: int = 0) -> BatchRef:
    return BatchRef(category, f"2026-12-06T09:{15 + minute:02d}:00+00:00", "2026-12-06T08:50:00Z")


def entry(
    osm_id: int,
    tags: dict[str, str],
    *,
    lat: float | None = LAT,
    lon: float | None = LON,
    osm_type: str = "node",
    batches: tuple[BatchRef, ...] | None = None,
) -> RawEntry:
    category = next((c for c, t in CATEGORY_TAGS.items() if t.items() <= tags.items()), "cafe")
    refs = batches if batches is not None else (batch_ref(category),)
    return RawEntry(SourceRef(osm_type, osm_id, refs), lat, lon, MappingProxyType(tags))


def validate(raw: RawEntry) -> Candidate | Rejection:
    return validate_entry(raw, default_config().categories, BBOX)


def candidate(
    osm_id: int,
    name: str,
    category: str = "restaurant",
    *,
    meters_north: float = 0,
    osm_type: str = "node",
    **extra: str,
) -> Candidate:
    result = validate(
        entry(osm_id, place_tags(category, name, **extra), lat=north_of(meters_north),
              osm_type=osm_type)
    )  # fmt: skip
    assert isinstance(result, Candidate), result
    return result
