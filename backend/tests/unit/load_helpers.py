"""Publications E5.7 de test pour E6 (docs/adr/007, section 8).

Les tests n'utilisent jamais backend/data/ : ce module écrit trois fichiers cohérents
(empreintes chaînées, compteurs exacts), au format du contrat E5.7 (etl/enrich/service.py).
Un test casse un seul élément à la fois en modifiant les documents avant leur écriture.
"""

from __future__ import annotations

import copy
import shutil
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any

from etl.enrich.hours import fallback_hours
from etl.extract.raw_store import sha256_bytes
from etl.settings import DEFAULT_CONFIG_DIR, EtlConfig, load_etl_config
from etl.transform.output import to_json_bytes

RUN_ID = "20261206T121825Z"
OSM_AS_OF = "2026-12-06T12:17:18Z"
REFERENCE = date(2026, 12, 6)  # date de référence d'E5.3 pour OSM_AS_OF
DAYS = ("mo", "tu", "we", "th", "fr", "sa", "su")
CURATION_SHA256 = "c" * 64
DECISIONS_SHA256 = "d" * 64
# Lieux de places_enriched.json hors catalogue : identifiants à partir de cette valeur.
FILLER_FIRST_ID = 9_000_000_000


def copy_config(tmp_path: Path) -> EtlConfig:
    """Copie de etl/config dans tmp_path : un test peut modifier categories.yaml sans risque."""
    directory = tmp_path / "config"
    shutil.copytree(DEFAULT_CONFIG_DIR, directory)
    return load_etl_config(directory)


def weekly(start: str = "09:00", end: str = "18:00") -> dict[str, list[dict[str, str]]]:
    return {day: [{"start": start, "end": end, "state": "open"}] for day in DAYS}


def assumed_values(config: EtlConfig) -> dict[str, dict[str, Any]]:
    """Horaires supposés {raw, weekly, is_24_7} de chaque catégorie, tels qu'E5.3 les publie."""
    return {
        code: {
            "raw": hours.raw,
            "weekly": copy.deepcopy(dict(hours.weekly or {})),
            "is_24_7": hours.is_24_7,
        }  # fmt: skip
        for code, hours in fallback_hours(config.categories, REFERENCE).items()
    }


def _provenance(place_id: str, category: str) -> dict[str, Any]:
    return {
        "origin": "osm",
        "source": place_id,
        "collections": [
            {
                "batch": category,
                "retrieved_at": "2026-12-06T12:19:07+00:00",
                "osm_data_as_of": OSM_AS_OF,
            }  # fmt: skip
        ],
    }


def attribute(place_id: str, category: str, tag: str | None, value: str | None) -> dict[str, Any]:
    """Attribut E3 : présent si `value` est renseignée, sinon manquant."""
    return {
        "tag": tag if value is not None else None,
        "value": value,
        "raw": value,
        "status": "present" if value is not None else "missing",
        "provenance": _provenance(place_id, category),
        "alternatives": [],
    }


def practical_value(value: Any, origin: str | None = "estimated") -> dict[str, Any]:
    """Valeur pratique E5.2 (coût, durée) ; `value` None : valeur manquante, sans origine."""
    present = value is not None
    return {
        "value": value,
        "status": "present" if present else "missing",
        "origin": origin if present else None,
        "basis": "défaut de la catégorie (estimation)" if present else "aucune donnée",
        "source": "etl/config/categories.yaml" if present else None,
        "observed_at": None,
    }


def hours_record(raw: str | None) -> dict[str, Any]:
    """Enregistrement E4 : osm_parsed si `raw` est renseigné, unknown sinon."""
    parsed = raw is not None
    return {
        "raw": raw,
        "evaluated": raw,
        "normalized": raw,
        "parse_status": "parsed" if parsed else "missing",
        "hours_status": "osm_parsed" if parsed else "unknown",
        "reasons": [] if parsed else ["aucun tag opening_hours"],
        "corrections": [],
        "warnings": [],
        "comments": [],
        "library_warnings": [],
        "weekly": weekly() if parsed else None,
        "weekly_variable": False,
        "is_24_7": False,
        "always_closed": False,
        "open_end": False,
        "split_shift": False,
        "timezone": "Africa/Casablanca",
    }


def place_record(
    osm_id: int,
    *,
    osm_type: str = "node",
    category: str = "monument",
    rank: int = 1,
    rank_in_category: int = 1,
    phase: str = "target",
    hours: str | None = "Mo-Su 09:00-18:00",
    assumed: dict[str, Any] | None = None,
    selected: bool = True,
) -> dict[str, Any]:
    """Enregistrement complet de catalogue.json (selected) ou de places_enriched.json.

    `assumed` : horaires supposés publiés {raw, weekly, is_24_7}, pour un lieu sans horaires
    OSM (`hours` None).
    """
    place_id = f"osm:{osm_type}/{osm_id}"
    coord_source = {"node": "node", "way": "way_center", "relation": "relation_center"}[osm_type]
    name = f"Lieu {osm_id}"
    record: dict[str, Any] = {
        "place_id": place_id,
        "category": category,
        "other_categories": [],
        "name": {
            "display": name,
            "display_source": "name",
            "original": name,
            "variants": {"name": name},
            "match_keys": [name.lower()],
            "changes": [],
            "source": place_id,
        },
        "name_alternatives": [],
        "coordinates": {
            "lat": 31.6258257,
            "lon": -7.9891608,
            "coord_source": coord_source,
            "source": place_id,
            "precision": "exact" if osm_type == "node" else "approx_center",
        },
        "attributes": {
            "opening_hours": attribute(place_id, category, "opening_hours", hours),
            "description": attribute(place_id, category, "description", None),
            "street": attribute(place_id, category, "addr:street", None),
        },
        "tags": {"name": name},
        "tag_origins": {},
        "tag_conflicts": {},
        "sources": [
            {
                "ref": f"{osm_type}/{osm_id}",
                "role": "primary",
                "tags": {"name": name},
                "batches": [
                    {
                        "batch": category,
                        "retrieved_at": "2026-12-06T12:19:07+00:00",
                        "osm_data_as_of": OSM_AS_OF,
                    }
                ],
            }  # fmt: skip
        ],
        "merged_group_id": None,
        "values": {
            "cost_mad": practical_value(50),
            "visit_duration_min": practical_value(60),
            "opening_hours": {
                "record": hours_record(hours),
                "origin": "osm",
                "basis": "horaires E4",
                "source": place_id,
                "observed_at": None,
            },
            "assumed_opening_hours": {
                "value": copy.deepcopy(assumed),
                "status": "present" if assumed is not None else "missing",
                "origin": "assumed" if assumed is not None else None,
                "basis": "hypothèse de la catégorie" if assumed is not None else "aucune",
                "source": "etl/config/categories.yaml" if assumed is not None else None,
                "observed_at": None,
            },
        },
        "scores": {
            "reliability": {"score": 1, "components": {}},
            "completeness": {"score": 0.5, "components": {}},
            "quality": 0.75,
            "osm_notoriety_proxy": {"score": 0.25, "signals": []},
            "rank_score": 0.521875,
        },
        "eligibility": {"eligible": True, "reasons": []},
        "tourism_relevance": {"value": "primary", "signals": ["tourism=attraction"]},
        "ambiguity": {"group_ids": [], "component_id": None, "resolution": "none"},
        "decisions": [],
        "excluded_by_decision": False,
        "warnings": {"clean": [], "values": [], "hours": []},
    }
    if selected:
        record["selection"] = {"rank": rank, "rank_in_category": rank_in_category, "phase": phase}
    return record


def sample_places() -> list[dict[str, Any]]:
    """Trois lieux sélectionnés : node, way, relation (identifiant > 2³¹)."""
    return [
        place_record(1, category="monument", rank=1, rank_in_category=1, phase="minimum"),
        place_record(2, osm_type="way", category="museum", rank=2, hours=None),
        place_record(
            14_419_694_301,
            osm_type="relation",
            category="monument",
            rank=3,
            rank_in_category=2,
            phase="fill",
        ),  # fmt: skip
    ]


def enriched_copy(record: dict[str, Any]) -> dict[str, Any]:
    """Enregistrement de places_enriched.json correspondant (sans bloc selection)."""
    enriched = copy.deepcopy(record)
    enriched.pop("selection", None)
    return enriched


def fillers(assumed: dict[str, dict[str, Any]]) -> list[dict[str, Any]]:
    """Un lieu non sélectionné sans horaires OSM par catégorie, avec son horaire supposé publié
    (option A de D8 pour toutes les catégories)."""
    return [
        place_record(
            FILLER_FIRST_ID + index, category=code, hours=None, assumed=value, selected=False
        )  # fmt: skip
        for index, (code, value) in enumerate(sorted(assumed.items()))
    ]


@dataclass
class Documents:
    """Les trois documents E5.7, avant sérialisation."""

    enriched: dict[str, Any]
    catalogue: dict[str, Any]
    report: dict[str, Any]
    run_id: str = RUN_ID


def documents(
    config: EtlConfig,
    places: list[dict[str, Any]] | None = None,
    *,
    enriched_places: list[dict[str, Any]] | None = None,
    run_id: str = RUN_ID,
) -> Documents:
    """Documents cohérents : empreintes calculées à l'écriture (write_documents)."""
    places = sample_places() if places is None else places
    if enriched_places is None:
        enriched_places = [enriched_copy(p) for p in places] + fillers(assumed_values(config))
    categories_sha256 = sha256_bytes((config.config_dir / "categories.yaml").read_bytes())
    by_category: dict[str, int] = {code: 0 for code in config.categories.codes}
    for place in places:
        by_category[place["category"]] = by_category.get(place["category"], 0) + 1
    return Documents(
        enriched={
            "format_version": 1,
            "run_id": run_id,
            "inputs": {
                "clean_sha256": "1" * 64,
                "duplicates_sha256": "2" * 64,
                "hours_sha256": "3" * 64,
                "categories_sha256": categories_sha256,
                "curation_sha256": CURATION_SHA256,
                "decisions_sha256": DECISIONS_SHA256,
            },
            "scoring": {},
            "count": len(enriched_places),
            "places": enriched_places,
        },
        catalogue={
            "format_version": 1,
            "run_id": run_id,
            "inputs": {
                "enriched_sha256": None,  # calculée par write_documents
                "curation_sha256": CURATION_SHA256,
                "decisions_sha256": DECISIONS_SHA256,
            },
            "count": len(places),
            "places": places,
        },
        report={
            "format_version": 1,
            "run_id": run_id,
            "inputs": {
                "enriched_sha256": None,
                "catalogue_sha256": None,
                "curation_sha256": CURATION_SHA256,
                "decisions_sha256": DECISIONS_SHA256,
            },
            "totals": {"input": len(enriched_places), "selected": len(places)},
            "by_category": [
                {"category": code, "selected": count} for code, count in by_category.items()
            ],
        },
        run_id=run_id,
    )


def output_dir(processed: Path, run_id: str = RUN_ID) -> Path:
    return processed / run_id / "enriched"


def write_documents(processed: Path, docs: Documents, *, chain: bool = True) -> Path:
    """Écrit les trois fichiers ; `chain` : empreintes chaînées recalculées (sinon, celles des
    documents sont gardées telles quelles). Renvoie le dossier de la collecte."""
    directory = output_dir(processed, docs.run_id)
    directory.mkdir(parents=True, exist_ok=True)
    enriched = to_json_bytes(docs.enriched)
    if chain:
        docs.catalogue["inputs"]["enriched_sha256"] = sha256_bytes(enriched)
    catalogue = to_json_bytes(docs.catalogue)
    if chain:
        docs.report["inputs"]["enriched_sha256"] = sha256_bytes(enriched)
        docs.report["inputs"]["catalogue_sha256"] = sha256_bytes(catalogue)
    files = {
        "places_enriched.json": enriched,
        "catalogue.json": catalogue,
        "selection_report.json": to_json_bytes(docs.report),
    }
    for name, content in files.items():
        (directory / name).write_bytes(content)
    return directory.parent


def write_publication(
    processed: Path, config: EtlConfig, places: list[dict[str, Any]] | None = None, **kwargs: Any
) -> Path:
    """Publication cohérente complète ; renvoie le dossier de la collecte."""
    return write_documents(processed, documents(config, places, **kwargs))
