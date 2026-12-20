"""E6.2 : lecture et contrôle de la publication E5.7 (docs/adr/007, section 6 et D9, D-A à D-C).

data/processed/<run_id>/enriched/
├── catalogue.json          lieux à charger (seule source des lieux, ADR 006)  ─┐
├── places_enriched.json    contrôles (empreintes, D9) et horaires D8 seulement ─┼─ LUS SEULEMENT
└── selection_report.json   chaîne d'empreintes et compteurs annoncés           ─┘

Règles :
- `latest` : collecte la plus récente dont la publication enriched/ est complète (les trois
  fichiers) ; une collecte plus récente incomplète est ignorée (D-A) ;
- refus si .enriched.staging/ ou .enriched.previous/ existe dans la collecte RETENUE (seule) :
  le chargeur ne fait pas la reprise d'E5.7 ;
- chaque fichier est lu une seule fois ; ses empreintes sont calculées sur les octets lus, et ce
  sont ces mêmes octets qui sont interprétés ; categories.yaml de même (D-C) ;
- les nombres JSON sont lus tels quels (aucune conversion) ; NaN, Infinity et tout nombre non
  fini sont refusés (D-B) ;
- tous les problèmes trouvés sont signalés ensemble (LoadInputError) ; rien n'est écrit.

Les valeurs de chaque lieu (types, précisions, plages, énumérations) sont contrôlées par la
conversion (etl/load/mapping.py), elle aussi avant toute écriture.
"""

from __future__ import annotations

import json
import math
import re
from collections import Counter
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml
from pydantic import ValidationError

from app.models.enums import SelectionPhase
from etl.enrich.inputs import PLACE_ID_PATTERN, RUN_ID_PATTERN
from etl.enrich.publish import (
    CATALOGUE_FILE,
    OUTPUT_FILES,
    OUTPUT_SUBDIR,
    PLACES_ENRICHED_FILE,
    PREVIOUS_SUBDIR,
    SELECTION_REPORT_FILE,
    STAGING_SUBDIR,
)
from etl.enrich.service import OUTPUT_FORMAT_VERSION
from etl.extract.raw_store import sha256_bytes
from etl.settings import CONFIG_FILES, CategoriesConfig

SHA256_PATTERN = re.compile(r"[0-9a-f]{64}")
PHASES = frozenset(phase.value for phase in SelectionPhase)
MAX_LISTED = 10  # éléments cités par message ; le nombre total est toujours donné


class LoadInputError(Exception):
    """Publication E5.7 ou configuration absente, illisible, mal formée ou incohérente."""

    def __init__(self, problems: Iterable[str]) -> None:
        self.problems = tuple(problems)
        lines = "\n".join(f"- {problem}" for problem in self.problems)
        super().__init__(f"publication invalide ({len(self.problems)} problème(s)) :\n{lines}")


class _NonFiniteNumber(ValueError):
    """Nombre JSON non fini (NaN, Infinity ou dépassement de capacité)."""


@dataclass(frozen=True)
class Publication:
    """Publication E5.7 lue et contrôlée.

    `places` : enregistrements de catalogue.json, intacts, dans l'ordre du fichier ;
    `enriched_places` : enregistrements de places_enriched.json, pour les horaires D8 seulement ;
    `categories` : configuration revalidée depuis les octets dont l'empreinte a été vérifiée.
    """

    run_id: str
    run_dir: Path
    catalogue_sha256: str
    enriched_sha256: str
    curation_sha256: str
    decisions_sha256: str | None
    categories_sha256: str
    places: tuple[dict[str, Any], ...]
    enriched_places: tuple[dict[str, Any], ...]
    categories: CategoriesConfig


# ---------------------------------------------------------------------------
# Localisation
# ---------------------------------------------------------------------------


def _is_complete(run_dir: Path) -> bool:
    return all((run_dir / OUTPUT_SUBDIR / name).is_file() for name in OUTPUT_FILES)


def resolve_publication(processed_dir: Path, run: str) -> str:
    """`latest` : collecte la plus récente avec une publication complète (D-A) ; sinon run_id
    au bon format (son contenu est contrôlé à la lecture)."""
    if run == "latest":
        runs = sorted(
            path.name
            for path in processed_dir.glob("*")
            if RUN_ID_PATTERN.fullmatch(path.name) and _is_complete(path)
        )
        if not runs:
            raise LoadInputError(
                [
                    f"aucune publication E5.7 complète dans {processed_dir} : "
                    "lancer d'abord `python -m etl enrich`"
                ]
            )
        return runs[-1]
    if not RUN_ID_PATTERN.fullmatch(run):
        raise LoadInputError(
            [f"identifiant de collecte invalide : {run!r} (attendu AAAAMMJJTHHMMSSZ ou latest)"]
        )
    return run


def check_no_interrupted_publication(run_dir: Path) -> None:
    """Refus si une publication E5.7 de CETTE collecte a été interrompue (section 6, étape 2)."""
    leftovers = [name for name in (STAGING_SUBDIR, PREVIOUS_SUBDIR) if (run_dir / name).exists()]
    if leftovers:
        raise LoadInputError(
            [
                f"{run_dir} : publication E5.7 interrompue ({', '.join(leftovers)} présent) ; "
                "relancer `python -m etl enrich` avant de charger"
            ]
        )


# ---------------------------------------------------------------------------
# Lecture
# ---------------------------------------------------------------------------


def _reject_constant(name: str) -> Any:
    raise _NonFiniteNumber(f"valeur non finie {name} refusée")


def _finite_float(text: str) -> float:
    value = float(text)
    if not math.isfinite(value):
        raise _NonFiniteNumber(f"nombre non fini {text} refusé")
    return value


def parse_json(content: bytes) -> Any:
    """JSON strict : nombres lus tels quels (float, int), NaN et infinis refusés (D-B)."""
    return json.loads(
        content.decode("utf-8"), parse_constant=_reject_constant, parse_float=_finite_float
    )


def _read_json(path: Path, problems: list[str]) -> tuple[dict[str, Any], str] | None:
    """Lit les octets UNE fois ; renvoie le document et l'empreinte de ces mêmes octets."""
    try:
        content = path.read_bytes()
    except FileNotFoundError:
        problems.append(f"{path} introuvable")
        return None
    except OSError as exc:
        problems.append(f"{path} illisible : {exc.strerror or exc}")
        return None
    try:
        data = parse_json(content)
    except _NonFiniteNumber as exc:
        problems.append(f"{path} : {exc}")
        return None
    except (UnicodeDecodeError, ValueError) as exc:
        problems.append(f"{path} : JSON invalide ({exc})")
        return None
    if not isinstance(data, dict):
        problems.append(f"{path} : la racine doit être un objet JSON")
        return None
    return data, sha256_bytes(content)


def read_categories(config_dir: Path, expected: CategoriesConfig) -> tuple[CategoriesConfig, str]:
    """D-C : octets de categories.yaml lus une fois, empreinte de ces octets, configuration
    revalidée depuis ces octets et comparée à celle reçue par le chargeur."""
    path = config_dir / CONFIG_FILES["categories"]
    try:
        content = path.read_bytes()
    except OSError as exc:
        raise LoadInputError([f"{path} illisible : {exc.strerror or exc}"]) from None
    try:
        data = yaml.safe_load(content.decode("utf-8"))
        categories = CategoriesConfig.model_validate(data)
    except (UnicodeDecodeError, yaml.YAMLError, ValidationError) as exc:
        detail = " ".join(str(exc).split())
        raise LoadInputError([f"{path} : configuration désormais invalide ({detail})"]) from None
    if categories != expected:
        raise LoadInputError(
            [f"{path} modifié depuis le chargement de la configuration : relancer la commande"]
        )
    return categories, sha256_bytes(content)


# ---------------------------------------------------------------------------
# Contrôles
# ---------------------------------------------------------------------------


def _listed(values: Iterable[Any]) -> str:
    ordered = sorted(values, key=str)
    shown = ", ".join(str(value) for value in ordered[:MAX_LISTED])
    more = len(ordered) - MAX_LISTED
    return f"{len(ordered)} : {shown}" + (f" (et {more} autre(s))" if more > 0 else "")


def is_strict_int(value: Any) -> bool:
    """Entier JSON strict : ni booléen, ni nombre à virgule (même 60.0) (D-B)."""
    return type(value) is int


def is_number(value: Any) -> bool:
    return type(value) in (int, float)


def _is_text(value: Any) -> bool:
    return isinstance(value, str) and bool(value)


def _is_sha256(value: Any) -> bool:
    return isinstance(value, str) and SHA256_PATTERN.fullmatch(value) is not None


def _check_header(
    name: str, data: Mapping[str, Any], run_id: str, input_keys: Sequence[str]
) -> list[str]:
    problems = []
    if data.get("format_version") != OUTPUT_FORMAT_VERSION:
        problems.append(
            f"{name} : format_version {data.get('format_version')!r} non pris en charge "
            f"(attendu {OUTPUT_FORMAT_VERSION})"
        )
    if data.get("run_id") != run_id:
        problems.append(f"{name} : run_id {data.get('run_id')!r} différent de la collecte {run_id}")
    inputs = data.get("inputs")
    if not isinstance(inputs, dict):
        problems.append(f"{name} : inputs absent ou mal formé")
    else:
        for key in input_keys:
            if key not in inputs:
                problems.append(f"{name} : inputs.{key} absent")
                continue
            value = inputs[key]
            nullable = key == "decisions_sha256"  # fichier de décisions facultatif (E5.7)
            if not (_is_sha256(value) or (nullable and value is None)):
                problems.append(f"{name} : inputs.{key} mal formé ({value!r})")
    if not isinstance(data.get("places", []), list):
        problems.append(f"{name} : places doit être une liste")
    return problems


def _get(record: Any, path: Sequence[str]) -> tuple[bool, Any]:
    """Valeur au chemin `path` ; (False, None) si une clé manque ou si un parent n'est pas un
    objet."""
    current = record
    for key in path:
        if not isinstance(current, dict) or key not in current:
            return False, None
        current = current[key]
    return True, current


def _text_or_none(value: Any) -> bool:
    return value is None or isinstance(value, str)


def _number_or_none(value: Any) -> bool:
    return value is None or is_number(value)


def _int_or_none(value: Any) -> bool:
    return value is None or is_strict_int(value)


def _is_mapping(value: Any) -> bool:
    return isinstance(value, dict)


def _mapping_or_none(value: Any) -> bool:
    return value is None or isinstance(value, dict)


def _str_mapping(value: Any) -> bool:
    return isinstance(value, dict) and all(isinstance(v, str) for v in value.values())


# Champs lus par la conversion (section 5) : présence et type JSON. Les valeurs (précision,
# plage, énumérations, cohérence valeur/origine) sont contrôlées par mapping.py.
CATALOGUE_FIELDS: tuple[tuple[tuple[str, ...], Callable[[Any], bool], str], ...] = (
    (("place_id",), _is_text, "texte"),
    (("category",), _is_text, "texte"),
    (("name", "display"), _is_text, "texte non vide"),
    (("name", "variants"), _str_mapping, "objet de textes"),
    (("coordinates", "lat"), is_number, "nombre"),
    (("coordinates", "lon"), is_number, "nombre"),
    (("coordinates", "precision"), _is_text, "texte"),
    (("attributes", "description", "status"), _is_text, "texte"),
    (("attributes", "description", "value"), _text_or_none, "texte ou null"),
    (("attributes", "street", "status"), _is_text, "texte"),
    (("attributes", "street", "value"), _text_or_none, "texte ou null"),
    (("tags",), _str_mapping, "objet de textes"),
    (("values", "cost_mad", "status"), _is_text, "texte"),
    (("values", "cost_mad", "value"), _number_or_none, "nombre ou null"),
    (("values", "cost_mad", "origin"), _text_or_none, "texte ou null"),
    (("values", "visit_duration_min", "status"), _is_text, "texte"),
    (("values", "visit_duration_min", "value"), _int_or_none, "entier ou null"),
    (("values", "visit_duration_min", "origin"), _text_or_none, "texte ou null"),
    (("values", "opening_hours", "record", "raw"), _text_or_none, "texte ou null"),
    (("values", "opening_hours", "record", "hours_status"), _is_text, "texte"),
    (("values", "opening_hours", "record", "weekly"), _mapping_or_none, "objet ou null"),
    (("values", "assumed_opening_hours", "status"), _is_text, "texte"),
    (("values", "assumed_opening_hours", "value"), _mapping_or_none, "objet ou null"),
    (("scores", "quality"), is_number, "nombre"),
    (("scores", "rank_score"), is_number, "nombre"),
    (("scores", "osm_notoriety_proxy", "score"), is_number, "nombre"),
    (("tourism_relevance", "value"), _is_text, "texte"),
    (("selection",), _is_mapping, "objet"),
)

# places_enriched.json n'est lu que pour D8 : catégorie et horaires supposés publiés.
ENRICHED_FIELDS: tuple[tuple[tuple[str, ...], Callable[[Any], bool], str], ...] = (
    (("place_id",), _is_text, "texte"),
    (("category",), _is_text, "texte"),
    (("values", "assumed_opening_hours", "status"), _is_text, "texte"),
    (("values", "assumed_opening_hours", "value"), _mapping_or_none, "objet ou null"),
)


def check_fields(
    label: str,
    record: Any,
    fields: Sequence[tuple[tuple[str, ...], Callable[[Any], bool], str]],
) -> list[str]:
    if not isinstance(record, dict):
        return [f"{label} : l'enregistrement doit être un objet"]
    problems = []
    for path, valid, expected in fields:
        found, value = _get(record, path)
        name = ".".join(path)
        if not found:
            problems.append(f"{label} : champ obligatoire absent : {name}")
        elif not valid(value):
            problems.append(f"{label} : {name} doit être {expected} ({value!r})")
    return problems


def _place_label(index: int, record: Any) -> str:
    place_id = record.get("place_id") if isinstance(record, dict) else None
    return (
        f"catalogue.json, lieu {index + 1} ({place_id})"
        if place_id
        else (f"catalogue.json, lieu {index + 1}")
    )


def check_catalogue_places(places: Sequence[Any], categories: CategoriesConfig) -> list[str]:
    """Identifiants, rangs, catégories, coordonnées et champs obligatoires (section 6)."""
    problems: list[str] = []
    known = set(categories.codes)
    ids: list[str] = []
    ranks: list[int] = []
    for index, record in enumerate(places):
        label = _place_label(index, record)
        problems.extend(check_fields(label, record, CATALOGUE_FIELDS))
        if not isinstance(record, dict):
            continue
        place_id = record.get("place_id")
        if isinstance(place_id, str):
            ids.append(place_id)
            if not PLACE_ID_PATTERN.fullmatch(place_id):
                problems.append(f"{label} : place_id mal formé (attendu osm:<type>/<id>)")
        category = record.get("category")
        if isinstance(category, str) and category not in known:
            problems.append(f"{label} : catégorie {category!r} absente de categories.yaml")
        lat_found, lat = _get(record, ("coordinates", "lat"))
        lon_found, lon = _get(record, ("coordinates", "lon"))
        if lat_found and is_number(lat) and not -90 <= lat <= 90:
            problems.append(f"{label} : latitude {lat!r} hors de [-90, 90]")
        if lon_found and is_number(lon) and not -180 <= lon <= 180:
            problems.append(f"{label} : longitude {lon!r} hors de [-180, 180]")
        selection = record.get("selection")
        if isinstance(selection, dict):
            problems.extend(_check_selection(label, selection, ranks))

    if duplicated := [pid for pid, n in Counter(ids).items() if n > 1]:
        problems.append(f"catalogue.json : place_id en double ({_listed(duplicated)})")
    if duplicated_ranks := [rank for rank, n in Counter(ranks).items() if n > 1]:
        problems.append(f"catalogue.json : rangs en double ({_listed(duplicated_ranks)})")
    expected = set(range(1, len(places) + 1))
    if missing := expected - set(ranks):
        problems.append(
            f"catalogue.json : rangs manquants dans 1..{len(places)} ({_listed(missing)})"
        )
    if outside := {rank for rank in ranks if rank not in expected}:
        problems.append(f"catalogue.json : rangs hors de 1..{len(places)} ({_listed(outside)})")
    return problems


def _check_selection(label: str, selection: Mapping[str, Any], ranks: list[int]) -> list[str]:
    problems = []
    rank = selection.get("rank")
    if is_strict_int(rank):
        ranks.append(rank)
    else:
        problems.append(f"{label} : selection.rank doit être un entier ({rank!r})")
    in_category = selection.get("rank_in_category")
    if not is_strict_int(in_category) or in_category <= 0:
        problems.append(
            f"{label} : selection.rank_in_category doit être un entier > 0 ({in_category!r})"
        )
    if selection.get("phase") not in PHASES:
        problems.append(f"{label} : selection.phase inconnue ({selection.get('phase')!r})")
    return problems


def check_counts(
    catalogue: Mapping[str, Any], enriched: Mapping[str, Any], report: Mapping[str, Any]
) -> list[str]:
    """Compteurs annoncés : un compteur absent n'est pas un refus, un compteur différent l'est."""
    problems: list[str] = []
    places = catalogue.get("places", [])
    enriched_places = enriched.get("places", [])
    totals = report.get("totals") if isinstance(report.get("totals"), dict) else {}

    def compare(label: str, announced: Any, actual: int) -> None:
        if announced is not None and announced != actual:
            problems.append(f"{label} = {announced!r}, alors que le catalogue en compte {actual}")

    compare("catalogue.json : count", catalogue.get("count"), len(places))
    compare("selection_report.json : totals.selected", totals.get("selected"), len(places))
    if enriched.get("count") is not None and enriched.get("count") != len(enriched_places):
        problems.append(
            f"places_enriched.json : count = {enriched.get('count')!r}, "
            f"alors que le fichier compte {len(enriched_places)} lieux"
        )
    if totals.get("input") is not None and totals.get("input") != len(enriched_places):
        problems.append(
            f"selection_report.json : totals.input = {totals.get('input')!r}, "
            f"alors que places_enriched.json compte {len(enriched_places)} lieux"
        )

    by_category = report.get("by_category")
    if isinstance(by_category, list):
        actual = Counter(p.get("category") for p in places if isinstance(p, dict))
        for entry in by_category:
            if not isinstance(entry, dict) or entry.get("selected") is None:
                continue
            category = entry.get("category")
            if entry["selected"] != actual.get(category, 0):
                problems.append(
                    f"selection_report.json : by_category {category!r} selected = "
                    f"{entry['selected']!r}, alors que le catalogue en compte "
                    f"{actual.get(category, 0)}"
                )
    elif by_category is not None:
        problems.append("selection_report.json : by_category doit être une liste")
    return problems


# ---------------------------------------------------------------------------
# Point d'entrée
# ---------------------------------------------------------------------------


def read_publication(
    processed_dir: Path, run: str, config_dir: Path, categories: CategoriesConfig
) -> Publication:
    """Section 6, étapes 1 à 3, et D9 : localise, lit et contrôle la publication E5.7.

    Lève LoadInputError avec tous les problèmes trouvés. Aucune écriture, aucune base.
    """
    run_id = resolve_publication(processed_dir, run)
    run_dir = processed_dir / run_id
    check_no_interrupted_publication(run_dir)
    checked_categories, categories_sha256 = read_categories(config_dir, categories)

    problems: list[str] = []
    output = run_dir / OUTPUT_SUBDIR
    read = {name: _read_json(output / name, problems) for name in OUTPUT_FILES}
    if problems:
        raise LoadInputError(problems)
    (catalogue, catalogue_sha256) = read[CATALOGUE_FILE]  # type: ignore[misc]
    (enriched, enriched_sha256) = read[PLACES_ENRICHED_FILE]  # type: ignore[misc]
    (report, _) = read[SELECTION_REPORT_FILE]  # type: ignore[misc]

    problems.extend(
        _check_header(
            CATALOGUE_FILE,
            catalogue,
            run_id,
            ("enriched_sha256", "curation_sha256", "decisions_sha256"),
        )
    )
    problems.extend(_check_header(PLACES_ENRICHED_FILE, enriched, run_id, ("categories_sha256",)))
    problems.extend(_check_header(SELECTION_REPORT_FILE, report, run_id, ("catalogue_sha256",)))
    if problems:
        raise LoadInputError(problems)

    # Chaîne d'empreintes (D9), sur les octets réellement lus.
    if report["inputs"]["catalogue_sha256"] != catalogue_sha256:
        problems.append(
            f"{CATALOGUE_FILE} : SHA-256 {catalogue_sha256} différent de celui cité par "
            f"{SELECTION_REPORT_FILE} ({report['inputs']['catalogue_sha256']})"
        )
    if catalogue["inputs"]["enriched_sha256"] != enriched_sha256:
        problems.append(
            f"{PLACES_ENRICHED_FILE} : SHA-256 {enriched_sha256} différent de celui cité par "
            f"{CATALOGUE_FILE} ({catalogue['inputs']['enriched_sha256']})"
        )
    if enriched["inputs"]["categories_sha256"] != categories_sha256:
        problems.append(
            f"categories.yaml : SHA-256 {categories_sha256} différent de celui utilisé par E5 "
            f"({enriched['inputs']['categories_sha256']}) : le fichier a changé depuis E5"
        )

    places = catalogue.get("places", [])
    enriched_places = enriched.get("places", [])
    problems.extend(check_counts(catalogue, enriched, report))
    problems.extend(check_catalogue_places(places, checked_categories))
    for index, record in enumerate(enriched_places):
        problems.extend(
            check_fields(f"places_enriched.json, lieu {index + 1}", record, ENRICHED_FIELDS)
        )
    if problems:
        raise LoadInputError(problems)

    return Publication(
        run_id=run_id,
        run_dir=run_dir,
        catalogue_sha256=catalogue_sha256,
        enriched_sha256=enriched_sha256,
        curation_sha256=catalogue["inputs"]["curation_sha256"],
        decisions_sha256=catalogue["inputs"]["decisions_sha256"],
        categories_sha256=categories_sha256,
        places=tuple(places),
        enriched_places=tuple(enriched_places),
        categories=checked_categories,
    )
