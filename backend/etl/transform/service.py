"""Orchestration de l'étape E3 : collecte brute → lieux nettoyés, rejets, doublons, rapport.

Garanties vérifiées par les tests :
- les données brutes sont seulement LUES (empreintes vérifiées par `RawRun.read_batch`) ;
- conservation : chaque élément OSM d'entrée apparaît exactement une fois en sortie, comme
  source d'un lieu ou comme rejet ; sinon le traitement échoue au lieu d'écrire un résultat faux ;
- reproductibilité : mêmes données brutes et même configuration → mêmes octets en sortie
  (aucune date d'exécution dans les fichiers, tri stable) ;
- rien n'est inventé : aucune valeur estimée ou supposée n'est appliquée en E3.
"""

from __future__ import annotations

import hashlib
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from types import MappingProxyType
from typing import Any

from etl.extract.elements import parse_element
from etl.extract.raw_store import BatchStatus, RawRun, RawStoreError, bbox_to_dict
from etl.extract.service import config_fingerprint
from etl.settings import BBox, EtlConfig
from etl.transform.decisions import REVIEW_DECISIONS_FILE, load_review_decisions
from etl.transform.dedup import DedupResult, deduplicate
from etl.transform.output import (
    DUPLICATES_FILE,
    OUTPUT_FORMAT_VERSION,
    PLACES_FILE,
    REJECTED_FILE,
    REPORT_FILE,
    write_outputs,
)
from etl.transform.provenance import BatchRef, FieldStatus, SourceRef
from etl.transform.validate import (
    REASON_KIND,
    TRACKED_ATTRIBUTES,
    Candidate,
    RawEntry,
    Rejection,
    RejectReason,
    validate_entry,
)

CLEAN_SUBDIR = "clean"


class TransformError(Exception):
    """Collecte introuvable, incomplète ou corrompue, ou incohérence interne."""


@dataclass(frozen=True)
class TransformResult:
    run_id: str
    output_dir: Path
    entries: int
    candidates: tuple[Candidate, ...]
    rejections: tuple[Rejection, ...]
    dedup: DedupResult
    report: dict[str, Any]


# ---------------------------------------------------------------------------
# Lecture de la collecte brute
# ---------------------------------------------------------------------------


def open_run(raw_dir: Path, run: str) -> RawRun:
    run_id = RawRun.latest_run_id(raw_dir) if run == "latest" else run
    if run_id is None:
        raise TransformError(
            f"aucune collecte dans {raw_dir} : lancer d'abord `python -m etl extract`"
        )
    try:
        raw_run = RawRun.open(raw_dir, run_id)
    except RawStoreError as exc:
        raise TransformError(str(exc)) from None
    if incomplete := [b.category for b in raw_run.batches() if b.status is not BatchStatus.DONE]:
        raise TransformError(
            f"collecte {run_id} incomplète (lots non terminés : {', '.join(incomplete)}) : "
            f"la reprendre avec `python -m etl extract --resume {run_id}`"
        )
    return raw_run


def read_raw_entries(raw_run: RawRun) -> tuple[list[RawEntry], int]:
    """Éléments uniques (type, id) de tous les lots, y compris ceux SANS coordonnées, avec les
    dates de chaque lot où ils apparaissent. Renvoie aussi le nombre d'éléments lus."""
    found: dict[tuple[str, int], dict[str, Any]] = {}
    total = 0
    malformed = 0
    for record in raw_run.batches():
        try:
            data = raw_run.read_batch(record.category)  # vérifie l'empreinte SHA-256
        except (RawStoreError, OSError, ValueError) as exc:
            raise TransformError(f"lot {record.category} illisible : {exc}") from None
        batch = BatchRef(record.category, record.fetched_at, record.osm_base_timestamp)
        for raw in data.get("elements", []):
            total += 1
            element = parse_element(raw)
            if element is not None:
                key, lat, lon, tags = element.key, element.lat, element.lon, dict(element.tags)
            else:
                osm_type, raw_id = str(raw.get("type", "unknown")), raw.get("id")
                if isinstance(raw_id, int) and raw_id > 0:
                    key = (osm_type, raw_id)  # type inconnu : rejeté plus loin (malformed)
                else:
                    malformed += 1
                    key = (osm_type, -malformed)
                lat = lon = None
                tags = {str(k): str(v) for k, v in (raw.get("tags") or {}).items()}
            entry = found.setdefault(key, {"lat": lat, "lon": lon, "tags": tags, "batches": []})
            entry["batches"].append(batch)

    entries = [
        RawEntry(
            SourceRef(osm_type, osm_id, tuple(value["batches"])),
            value["lat"],
            value["lon"],
            MappingProxyType(value["tags"]),
        )
        for (osm_type, osm_id), value in sorted(found.items())
    ]
    return entries, total


# ---------------------------------------------------------------------------
# Traitement
# ---------------------------------------------------------------------------


def _file_sha256(path: Path) -> str | None:
    return hashlib.sha256(path.read_bytes()).hexdigest() if path.is_file() else None


def run_transform(
    config: EtlConfig,
    *,
    run: str = "latest",
    raw_dir: Path | None = None,
    processed_dir: Path | None = None,
    decisions_path: Path | None = None,
) -> TransformResult:
    raw_dir = raw_dir or config.raw_dir
    processed_dir = processed_dir or config.processed_dir
    decisions_path = decisions_path or config.config_dir / REVIEW_DECISIONS_FILE
    decisions = load_review_decisions(decisions_path)  # ConfigError si mal formé

    raw_run = open_run(raw_dir, run)
    area = BBox(**raw_run.area_bbox)  # zone de LA collecte : référence pour « hors zone »
    entries, total_raw = read_raw_entries(raw_run)

    candidates: list[Candidate] = []
    rejections: list[Rejection] = []
    for entry in entries:
        result = validate_entry(entry, config.categories, area)
        (candidates if isinstance(result, Candidate) else rejections).append(result)

    priority = {c.code: c.priority for c in config.categories.categories}
    dedup = deduplicate(candidates, config.pipeline.dedup, priority, decisions)

    place_sources = sum(len(p.sources) for p in dedup.places)
    if len(entries) != len(rejections) + place_sources:
        raise TransformError(
            f"conservation non respectée : {len(entries)} éléments en entrée, "
            f"{len(rejections)} rejetés + {place_sources} sources de lieux"
        )

    rejections.sort(key=lambda r: (r.reason.value, r.source.osm_type, r.source.osm_id))
    report = build_report(
        config, raw_run, entries, total_raw, candidates, rejections, dedup, decisions_path
    )
    output_dir = processed_dir / raw_run.run_id / CLEAN_SUBDIR
    header = {"format_version": OUTPUT_FORMAT_VERSION, "run_id": raw_run.run_id}
    write_outputs(
        output_dir,
        {
            PLACES_FILE: {
                **header,
                "count": len(dedup.places),
                "places": [p.to_dict() for p in dedup.places],
            },
            REJECTED_FILE: {
                **header,
                "count": len(rejections),
                "rejected": [r.to_dict() for r in rejections],
            },
            DUPLICATES_FILE: {
                **header,
                "merged": [g.to_dict() for g in dedup.merged],
                "ambiguous": [g.to_dict() for g in dedup.ambiguous],
            },
            REPORT_FILE: report,
        },
    )
    return TransformResult(
        raw_run.run_id,
        output_dir,
        len(entries),
        tuple(candidates),
        tuple(rejections),
        dedup,
        report,
    )


# ---------------------------------------------------------------------------
# Rapport
# ---------------------------------------------------------------------------


def _sorted_counter(counter: Counter[str]) -> dict[str, int]:
    return dict(sorted(counter.items()))


def build_report(
    config: EtlConfig,
    raw_run: RawRun,
    entries: list[RawEntry],
    total_raw: int,
    candidates: list[Candidate],
    rejections: list[Rejection],
    dedup: DedupResult,
    decisions_path: Path,
) -> dict[str, Any]:
    places = dedup.places
    current_config = config_fingerprint(config)
    codes = [c.code for c in config.categories.by_priority()]

    by_category: dict[str, dict[str, Any]] = {
        code: {
            "elements": 0,
            "rejected": 0,
            "candidates": 0,
            "places": 0,
            "rejected_by_reason": Counter(),
        }
        for code in codes
    }
    for rejection in rejections:
        stats = by_category.setdefault(
            rejection.category or "?",
            {"elements": 0, "rejected": 0, "candidates": 0, "places": 0,
             "rejected_by_reason": Counter()},
        )  # fmt: skip
        stats["elements"] += 1
        stats["rejected"] += 1
        stats["rejected_by_reason"][rejection.reason.value] += 1
    for candidate in candidates:
        by_category[candidate.category]["elements"] += 1
        by_category[candidate.category]["candidates"] += 1
    for place in places:
        by_category[place.category]["places"] += 1
    for stats in by_category.values():
        stats["rejected_by_reason"] = _sorted_counter(stats["rejected_by_reason"])

    completeness = {
        spec.name: {status.value: 0 for status in FieldStatus} for spec in TRACKED_ATTRIBUTES
    }
    conflicts: Counter[str] = Counter()
    for place in places:
        for name, attr in place.attributes.items():
            completeness[name][attr.status.value] += 1
        conflicts.update(
            w.removeprefix("conflict_") for w in place.warnings if w.startswith("conflict_")
        )

    reasons = Counter(r.reason.value for r in rejections)
    return {
        "format_version": OUTPUT_FORMAT_VERSION,
        "step": "E3 nettoyage, normalisation et dédoublonnage",
        "inputs": {
            "run_id": raw_run.run_id,
            "area_bbox": raw_run.area_bbox,
            "area_matches_current_config": raw_run.area_bbox
            == bbox_to_dict(config.pipeline.area.bbox),
            "batches": {
                b.category: {
                    "file": b.file,
                    "content_sha256": b.content_sha256,
                    "element_count": b.element_count,
                    "retrieved_at": b.fetched_at,
                    "osm_data_as_of": b.osm_base_timestamp,
                }
                for b in raw_run.batches()
            },
            "collection_config_sha256": raw_run.config_sha256,
            "current_config_sha256": current_config,
            "config_changed_since_collection": raw_run.config_sha256 != current_config,
            "review_decisions_sha256": _file_sha256(decisions_path),
        },
        "settings": {"dedup": config.pipeline.dedup.model_dump()},
        "counts": {
            "raw_elements_read": total_raw,
            "unique_elements": len(entries),
            "in_several_batches": sum(1 for e in entries if len(e.source.batches) > 1),
            "candidates": len(candidates),
            "rejected": len(rejections),
            "places": len(places),
            "merged_groups": len(dedup.merged),
            "elements_absorbed_by_merges": sum(len(g.members) - 1 for g in dedup.merged),
            "ambiguous_groups": len(dedup.ambiguous),
        },
        "conservation": {
            "unique_elements": len(entries),
            "rejected": len(rejections),
            "place_sources": sum(len(p.sources) for p in places),
            "ok": len(entries) == len(rejections) + sum(len(p.sources) for p in places),
        },
        "rejected_by_reason": {
            reason.value: reasons.get(reason.value, 0) for reason in RejectReason
        },
        "rejected_by_kind": _sorted_counter(Counter(REASON_KIND[r.reason] for r in rejections)),
        "by_category": by_category,
        "names": {
            "display_source": _sorted_counter(Counter(p.name.display_source for p in places)),
            "changes": _sorted_counter(Counter(c for p in places for c in p.name.changes)),
        },
        "attributes_completeness": completeness,
        "attribute_conflicts": _sorted_counter(conflicts),
        "warnings": _sorted_counter(Counter(w for p in places for w in p.warnings)),
        "review_decisions": [d.to_dict() for d in dedup.decisions],
    }
