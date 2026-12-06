"""Orchestration de l'étape E4 : lieux nettoyés (E3) -> horaires interprétés + rapport.

data/processed/<run_id>/
├── clean/places.json          entrée E3, LUE SEULEMENT (empreinte vérifiée avant et après)
└── hours/
    ├── places_hours.json      un enregistrement par lieu, indexé par place_id
    └── hours_report.json      statistiques, valeurs non interprétées, conservation

Garanties vérifiées par les tests :
- les sorties E3 (et les données brutes E2) ne sont jamais modifiées ;
- conservation : chaque lieu d'entrée apparaît exactement une fois en sortie (823 sur le run réel) ;
- reproductibilité : même entrée -> mêmes octets ; la date de référence de la grille
  hebdomadaire vient des données (osm_data_as_of), jamais de l'horloge ;
- rien n'est inventé : les horaires de repli de categories.yaml ne sont PAS appliqués.
"""

from __future__ import annotations

import hashlib
import json
from collections import Counter
from dataclasses import dataclass
from datetime import date, datetime
from importlib.metadata import version
from pathlib import Path
from typing import Any

from app.domain.opening_hours import CORRECTION_NAMES, HOURS_STATUS, HoursAnalysis, ParseStatus
from app.domain.opening_hours.analyzer import WARNING_ORDER, analyze, reference_weeks
from app.domain.opening_hours.evaluation import COUNTRY, TIMEZONE_NAME
from etl.settings import EtlConfig
from etl.transform.output import PLACES_FILE, write_outputs
from etl.transform.service import CLEAN_SUBDIR

HOURS_SUBDIR = "hours"
PLACES_HOURS_FILE = "places_hours.json"
HOURS_REPORT_FILE = "hours_report.json"
OUTPUT_FORMAT_VERSION = 1
SUPPORTED_INPUT_VERSIONS = frozenset({1})
LIBRARY = "opening-hours-py"


class HoursError(Exception):
    """Entrée E3 introuvable, illisible ou incohérente, ou garantie non respectée."""


@dataclass(frozen=True)
class HoursResult:
    run_id: str
    input_path: Path
    output_dir: Path
    analyses: dict[str, HoursAnalysis]
    report: dict[str, Any]


# ---------------------------------------------------------------------------
# Entrée E3
# ---------------------------------------------------------------------------


def find_places_file(processed_dir: Path, run: str) -> Path:
    if run == "latest":
        runs = sorted(
            p.parent.parent.name for p in processed_dir.glob(f"*/{CLEAN_SUBDIR}/{PLACES_FILE}")
        )
        if not runs:
            raise HoursError(
                f"aucune sortie E3 dans {processed_dir} : lancer d'abord `python -m etl transform`"
            )
        run = runs[-1]
    path = processed_dir / run / CLEAN_SUBDIR / PLACES_FILE
    if not path.is_file():
        raise HoursError(
            f"{path} introuvable : lancer d'abord `python -m etl transform --run {run}`"
        )
    return path


def sha256_of(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def read_places(path: Path) -> dict[str, Any]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise HoursError(f"{path} illisible : {exc}") from None
    if data.get("format_version") not in SUPPORTED_INPUT_VERSIONS:
        raise HoursError(f"{path} : format {data.get('format_version')!r} non pris en charge")
    places = data.get("places")
    if not isinstance(places, list) or data.get("count") != len(places):
        raise HoursError(f"{path} : liste de lieux absente ou compteur incohérent")
    ids = [p.get("place_id") for p in places]
    if len(set(ids)) != len(ids):
        raise HoursError(f"{path} : identifiants de lieux en double")
    return data


def reference_date(places: list[dict[str, Any]]) -> date:
    """Date des données OSM la plus récente (osm_data_as_of) : base de la grille hebdomadaire."""
    stamps = [
        batch["osm_data_as_of"]
        for place in places
        for source in place.get("sources", [])
        for batch in source.get("batches", [])
        if batch.get("osm_data_as_of")
    ]
    if not stamps:
        raise HoursError("aucune date osm_data_as_of dans l'entrée : date de référence inconnue")
    return datetime.fromisoformat(max(stamps).replace("Z", "+00:00")).date()


# ---------------------------------------------------------------------------
# Traitement
# ---------------------------------------------------------------------------


def analyze_place(place: dict[str, Any], reference: date) -> HoursAnalysis:
    attribute = place["attributes"]["opening_hours"]
    raw = attribute["raw"] if attribute["status"] != "missing" else None
    coords = (place["coordinates"]["lat"], place["coordinates"]["lon"])
    return analyze(raw, reference=reference, coords=coords)


def place_record(place: dict[str, Any], analysis: HoursAnalysis) -> dict[str, Any]:
    attribute = place["attributes"]["opening_hours"]
    return {
        "place_id": place["place_id"],
        "category": place["category"],
        "name": place["name"]["display"],
        "coordinates": {"lat": place["coordinates"]["lat"], "lon": place["coordinates"]["lon"]},
        "opening_hours": analysis.to_dict(),
        # Attribut E3 d'origine, recopié tel quel : tag lu, statut, provenance, alternatives.
        "source_attribute": {
            "tag": attribute["tag"],
            "status": attribute["status"],
            "provenance": attribute["provenance"],
            "alternatives": attribute["alternatives"],
        },
    }


def run_hours(
    config: EtlConfig, *, run: str = "latest", processed_dir: Path | None = None
) -> HoursResult:
    processed_dir = processed_dir or config.processed_dir
    input_path = find_places_file(processed_dir, run)
    input_sha = sha256_of(input_path)
    data = read_places(input_path)
    places = data["places"]
    reference = reference_date(places)

    analyses = {place["place_id"]: analyze_place(place, reference) for place in places}
    records = [place_record(place, analyses[place["place_id"]]) for place in places]
    records.sort(key=lambda r: r["place_id"])

    if {r["place_id"] for r in records} != {p["place_id"] for p in places} or len(records) != len(
        places
    ):
        raise HoursError(
            f"conservation non respectée : {len(places)} lieux en entrée, {len(records)} en sortie"
        )

    report = build_report(data, input_path, input_sha, reference, places, analyses)
    output_dir = processed_dir / data["run_id"] / HOURS_SUBDIR
    write_outputs(
        output_dir,
        {
            PLACES_HOURS_FILE: {
                "format_version": OUTPUT_FORMAT_VERSION,
                "run_id": data["run_id"],
                "count": len(records),
                "places": records,
            },
            HOURS_REPORT_FILE: report,
        },
    )
    if sha256_of(input_path) != input_sha:
        raise HoursError(f"{input_path} a été modifié pendant le traitement")
    return HoursResult(data["run_id"], input_path, output_dir, analyses, report)


# ---------------------------------------------------------------------------
# Rapport
# ---------------------------------------------------------------------------


def _sorted(counter: Counter[str]) -> dict[str, int]:
    return dict(sorted(counter.items()))


def build_report(
    data: dict[str, Any],
    input_path: Path,
    input_sha: str,
    reference: date,
    places: list[dict[str, Any]],
    analyses: dict[str, HoursAnalysis],
) -> dict[str, Any]:
    by_id = {p["place_id"]: p for p in places}
    items = sorted(analyses.items())
    present = [(pid, a) for pid, a in items if a.parse_status is not ParseStatus.MISSING]

    statuses = sorted(set(HOURS_STATUS.values()))
    by_category: dict[str, dict[str, int]] = {}
    for pid, analysis in items:
        stats = by_category.setdefault(
            by_id[pid]["category"], {"places": 0, **dict.fromkeys(statuses, 0)}
        )
        stats["places"] += 1
        stats[analysis.hours_status] += 1

    corrections: dict[str, dict[str, Any]] = {
        name: {"places": 0, "values": []} for name in CORRECTION_NAMES
    }
    for _pid, analysis in present:
        for correction in analysis.corrections:
            entry = corrections[correction.name]
            entry["places"] += 1
            pair = {"before": correction.before, "after": correction.after}
            if pair not in entry["values"]:
                entry["values"].append(pair)
    for entry in corrections.values():
        entry["values"].sort(key=lambda v: v["before"])

    def listing(status: ParseStatus) -> list[dict[str, Any]]:
        return [
            {
                "place_id": pid,
                "name": by_id[pid]["name"]["display"],
                "category": by_id[pid]["category"],
                "raw": analysis.raw,
                "reasons": list(analysis.reasons),
            }
            for pid, analysis in present
            if analysis.parse_status is status
        ]

    parsed = [a for _, a in present if a.hours_status == "osm_parsed"]
    return {
        "format_version": OUTPUT_FORMAT_VERSION,
        "step": "E4 interprétation des horaires d'ouverture",
        "inputs": {
            "run_id": data["run_id"],
            "places_file": input_path.name,
            "places_sha256": input_sha,
            "reference_date": reference.isoformat(),
            "reference_weeks": [m.isoformat() for m in reference_weeks(reference)],
            "library": {"name": LIBRARY, "version": version(LIBRARY)},
            "timezone": TIMEZONE_NAME,
            "holiday_country": COUNTRY,
            "fallback_hours_applied": False,
        },
        "counts": {
            "places_in": len(places),
            "places_out": len(analyses),
            "with_opening_hours_tag": len(present),
            "distinct_values": len({a.raw for _, a in present}),
        },
        "conservation": {
            "places_in": len(places),
            "places_out": len(analyses),
            "ok": len(places) == len(analyses) and set(by_id) == set(analyses),
        },
        "parse_status": {s.value: sum(a.parse_status is s for _, a in items) for s in ParseStatus},
        "hours_status": _sorted(Counter(a.hours_status for _, a in items)),
        "by_category": dict(sorted(by_category.items())),
        "corrections": corrections,
        "warnings": {w: sum(w in a.warnings for _, a in items) for w in WARNING_ORDER},
        "features": {
            "is_24_7": sum(a.is_24_7 for a in parsed),
            "always_closed": sum(a.always_closed for a in parsed),
            "open_end": sum(a.open_end for a in parsed),
            "overnight": sum("overnight" in a.warnings for a in parsed),
            "split_shift": sum(a.split_shift for a in parsed),
            "weekly_grid": sum(a.weekly is not None for a in parsed),
            "weekly_variable": sum(a.weekly_variable for a in parsed),
            "with_comment": sum(bool(a.comments) for a in parsed),
        },
        "uninterpretable": listing(ParseStatus.UNINTERPRETABLE),
        "invalid_syntax": listing(ParseStatus.INVALID_SYNTAX),
        "library_warnings": _sorted(Counter(w for _, a in present for w in a.library_warnings)),
        "places_with_alternative_values": sum(
            bool(by_id[pid]["attributes"]["opening_hours"]["alternatives"]) for pid, _ in items
        ),
    }
