"""E6.2 : conversion de la publication E5.7 en valeurs de colonnes (docs/adr/007, section 5).

Pur et déterministe : aucune base, aucune fonction spatiale, aucun recalcul E5. Seule exception,
encadrée par D8 : le secours `fallback_hours()` d'E5.3 pour une catégorie sans horaires supposés
publiés.

Règles :
- valeurs reprises telles quelles ; jamais complétées, arrondies ni tronquées : une valeur hors
  du contrat (type, précision, plage, énumération, longueur) est un refus (D-B) ;
- colonnes NUMERIC alimentées par Decimal(repr(x)) : écriture décimale exacte des nombres E5 ;
- `enriched` : copie profonde de l'enregistrement complet du catalogue, selection comprise (D3) ;
- position : `lon` et `lat` repris de coordinates ; la géométrie est construite par E6.3 avec
  ST_SetSRID(ST_MakePoint(lon, lat), 4326) (D-D) ;
- catégorie : `category_code`, remplacé par `category_id` par E6.3 ; `catalogue_load_id` est
  aussi renseigné par E6.3 (D4, étape 5).
Tous les problèmes trouvés sont signalés ensemble (LoadMappingError) ; rien n'est écrit.
"""

from __future__ import annotations

import copy
import json
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from decimal import Decimal
from enum import StrEnum
from typing import Any, TypeVar

from app.domain.opening_hours.schema import WEEKDAY_KEYS
from app.models.enums import (
    CoordPrecision,
    HoursStatus,
    OsmType,
    PoiSource,
    SelectionPhase,
    TourismRelevance,
    ValueOrigin,
)
from etl.enrich.hours import EnrichHoursError, fallback_hours
from etl.hours.service import HoursError, reference_date
from etl.load.reader import Publication, is_number, is_strict_int
from etl.settings import CategoriesConfig, Category

SCORE_DECIMALS = 6  # NUMERIC(7,6), D6
COST_DECIMALS = 2  # NUMERIC(8,2)
COST_LIMIT = Decimal("1000000")  # NUMERIC(8,2) : au plus 6 chiffres avant la virgule
NAME_MAX_LENGTH = 255  # VARCHAR(255) : name, name_fr, name_ar
PLACE_ID_MAX_LENGTH = 40  # VARCHAR(40), D2
BIGINT_MAX = 2**63 - 1
ATTRIBUTE_STATUSES = frozenset({"present", "missing", "invalid"})  # E3 (provenance.py)
ADDRESS_TAGS = (("housenumber", "addr:housenumber"), ("postcode", "addr:postcode"),
                ("city", "addr:city"))  # fmt: skip
INTERVAL_KEYS = frozenset({"start", "end", "state"})

E = TypeVar("E", bound=StrEnum)


class LoadMappingError(Exception):
    """Valeurs de la publication impossibles à convertir sans les altérer."""

    def __init__(self, problems: Iterable[str]) -> None:
        self.problems = tuple(problems)
        lines = "\n".join(f"- {problem}" for problem in self.problems)
        super().__init__(f"conversion impossible ({len(self.problems)} problème(s)) :\n{lines}")


class _Invalid(ValueError):
    """Valeur refusée ; le message est complété par le lieu et le champ."""


# ---------------------------------------------------------------------------
# Valeurs élémentaires (D-B)
# ---------------------------------------------------------------------------


def to_decimal(value: Any, decimals: int) -> Decimal:
    """Decimal(repr(x)) : écriture décimale exacte ; refus au-delà de `decimals` décimales."""
    if not is_number(value):
        raise _Invalid(f"nombre attendu ({value!r})")
    result = Decimal(repr(value))
    if not result.is_finite():
        raise _Invalid(f"nombre non fini refusé ({value!r})")
    exponent = result.as_tuple().exponent
    if isinstance(exponent, int) and exponent < -decimals:
        raise _Invalid(f"{value!r} a plus de {decimals} décimales (aucun arrondi)")
    return result


def score(value: Any) -> Decimal:
    result = to_decimal(value, SCORE_DECIMALS)
    if not 0 <= result <= 1:
        raise _Invalid(f"{value!r} hors de [0, 1]")
    return result


def strict_int(value: Any) -> int:
    if not is_strict_int(value):
        raise _Invalid(f"entier attendu ({value!r})")
    return value


def positive_int(value: Any) -> int:
    result = strict_int(value)
    if result <= 0:
        raise _Invalid(f"entier > 0 attendu ({value!r})")
    return result


def enum_value(enum: type[E], value: Any) -> E:
    try:
        return enum(value)
    except ValueError:
        allowed = ", ".join(member.value for member in enum)
        raise _Invalid(f"valeur {value!r} inconnue (attendu : {allowed})") from None


def bounded_text(value: Any, max_length: int) -> str:
    if not isinstance(value, str) or not value:
        raise _Invalid(f"texte non vide attendu ({value!r})")
    if len(value) > max_length:
        raise _Invalid(f"{len(value)} caractères, au plus {max_length} (aucune troncature)")
    return value


def optional_name(value: Any) -> str | None:
    return None if value is None else bounded_text(value, NAME_MAX_LENGTH)


# ---------------------------------------------------------------------------
# Un lieu
# ---------------------------------------------------------------------------


def osm_reference(place_id: Any) -> tuple[OsmType, int]:
    """osm_type et osm_id déduits du place_id « osm:<type>/<id> » (D2)."""
    text = bounded_text(place_id, PLACE_ID_MAX_LENGTH)
    prefix, _, rest = text.partition(":")
    osm_type, _, osm_id = rest.partition("/")
    if prefix != "osm" or not osm_id.isdigit() or osm_id.startswith("0"):
        raise _Invalid(f"place_id {text!r} mal formé (attendu osm:<type>/<id>)")
    number = int(osm_id)
    if number > BIGINT_MAX:
        raise _Invalid(f"identifiant OSM {number} hors de BIGINT")
    return enum_value(OsmType, osm_type), number


def attribute_value(attribute: Mapping[str, Any]) -> str | None:
    """Valeur d'un attribut E3 : seulement s'il est présent ; NULL s'il manque ou est invalide."""
    status = attribute["status"]
    if status not in ATTRIBUTE_STATUSES:
        raise _Invalid(f"statut {status!r} inconnu")
    if status != "present":
        return None
    if not isinstance(attribute["value"], str) or not attribute["value"]:
        raise _Invalid(f"attribut présent sans valeur ({attribute['value']!r})")
    return attribute["value"]


def address(record: Mapping[str, Any]) -> dict[str, str] | None:
    """D7 : éléments présents seulement ; street normalisée (E3), autres tags bruts."""
    elements: dict[str, str] = {}
    street = attribute_value(record["attributes"]["street"])
    if street is not None:
        elements["street"] = street
    for key, tag in ADDRESS_TAGS:
        if (value := record["tags"].get(tag)) is not None:
            elements[key] = value
    return elements or None


def practical(value: Mapping[str, Any], convert: Callable[[Any], Any]) -> tuple[Any, Any]:
    """(valeur, origine) d'une valeur pratique E5.2 ; `missing` : les deux à NULL."""
    status = value["status"]
    if status == "missing":
        if value["value"] is not None or value["origin"] is not None:
            raise _Invalid("valeur manquante avec une valeur ou une origine")
        return None, None
    if status != "present":
        raise _Invalid(f"statut {status!r} inconnu")
    if value["value"] is None or value["origin"] is None:
        raise _Invalid("valeur présente sans valeur ou sans origine")
    return convert(value["value"]), enum_value(ValueOrigin, value["origin"])


def cost(value: Any) -> Decimal:
    result = to_decimal(value, COST_DECIMALS)
    if not 0 <= result < COST_LIMIT:
        raise _Invalid(f"{value!r} hors de [0, {COST_LIMIT}[ (NUMERIC(8,2))")
    return result


def assumed_hours(value: Mapping[str, Any]) -> dict[str, Any] | None:
    status = value["status"]
    if status == "missing":
        if value["value"] is not None:
            raise _Invalid("horaires supposés manquants avec une valeur")
        return None
    if status != "present" or value["value"] is None:
        raise _Invalid(f"statut {status!r} incohérent avec la valeur")
    return copy.deepcopy(value["value"])


def _hours(record: Mapping[str, Any]) -> dict[str, Any]:
    """Horaires observés (D8) : grille E4 seulement pour un lieu osm_parsed."""
    hours = record["values"]["opening_hours"]["record"]
    status = enum_value(HoursStatus, hours["hours_status"])
    weekly = hours["weekly"] if status is HoursStatus.OSM_PARSED else None  # D8
    return {
        "opening_hours_raw": hours["raw"],
        "opening_hours": copy.deepcopy(weekly),
        "hours_status": status,
    }


def poi_values(record: Mapping[str, Any]) -> dict[str, Any]:
    """Colonnes de pois d'un lieu du catalogue (section 5, D2, D3, D7, D8, D-B, D-D).

    Hors du résultat : id, catalogue_load_id et category_id (E6.3), created_at/updated_at,
    popularity_score, embedding et curation_status (non alimentés, valeurs par défaut).
    Lève LoadMappingError avec tous les problèmes du lieu.
    """
    label = f"{record.get('place_id')}"
    problems: list[str] = []
    values: dict[str, Any] = {}

    def take(field: str, compute: Callable[[], Any], column: str | None = None) -> None:
        try:
            result = compute()
        except _Invalid as exc:
            problems.append(f"{label} : {field} : {exc}")
            return
        if column is None:
            values.update(result)
        else:
            values[column] = result

    names = record["name"]
    variants = names["variants"]
    scores = record["scores"]
    selection = record["selection"]
    costs = record["values"]["cost_mad"]
    durations = record["values"]["visit_duration_min"]

    take("place_id", lambda: bounded_text(record["place_id"], PLACE_ID_MAX_LENGTH), "place_id")
    values["source"] = PoiSource.OSM
    take(
        "place_id",
        lambda: dict(zip(("osm_type", "osm_id"), osm_reference(record["place_id"]), strict=True)),
    )
    take("name.display", lambda: bounded_text(names["display"], NAME_MAX_LENGTH), "name")
    take('name.variants["name:fr"]', lambda: optional_name(variants.get("name:fr")), "name_fr")
    take(
        'name.variants["name:ar"]',
        lambda: optional_name(variants.get("name:ar", variants.get("name(ar)"))),
        "name_ar",
    )
    values["category_code"] = record["category"]
    take(
        "attributes.description",
        lambda: attribute_value(record["attributes"]["description"]),
        "description_text",
    )
    values["tags"] = copy.deepcopy(record["tags"])
    values["lon"] = record["coordinates"]["lon"]
    values["lat"] = record["coordinates"]["lat"]
    take(
        "coordinates.precision",
        lambda: enum_value(CoordPrecision, record["coordinates"]["precision"]),
        "coord_precision",
    )
    take("adresse", lambda: address(record), "address")
    take("values.opening_hours", lambda: _hours(record))
    take(
        "values.assumed_opening_hours",
        lambda: assumed_hours(record["values"]["assumed_opening_hours"]),
        "assumed_opening_hours",
    )
    take(
        "values.cost_mad",
        lambda: dict(
            zip(("estimated_cost_mad", "cost_origin"), practical(costs, cost), strict=True)
        ),  # fmt: skip
    )
    take(
        "values.visit_duration_min",
        lambda: dict(
            zip(
                ("visit_duration_min", "duration_origin"),
                practical(durations, positive_int),
                strict=True,
            )  # fmt: skip
        ),
    )
    take("scores.quality", lambda: score(scores["quality"]), "data_quality")
    take("scores.rank_score", lambda: score(scores["rank_score"]), "rank_score")
    take(
        "scores.osm_notoriety_proxy.score",
        lambda: score(scores["osm_notoriety_proxy"]["score"]),
        "osm_notoriety_proxy",
    )
    take(
        "tourism_relevance.value",
        lambda: enum_value(TourismRelevance, record["tourism_relevance"]["value"]),
        "tourism_relevance",
    )
    take("selection.rank", lambda: positive_int(selection.get("rank")), "rank")
    take(
        "selection.rank_in_category",
        lambda: positive_int(selection.get("rank_in_category")),
        "rank_in_category",
    )
    take("selection.phase", lambda: enum_value(SelectionPhase, selection.get("phase")), "phase")
    values["is_active"] = True
    values["enriched"] = copy.deepcopy(dict(record))  # D3 : enregistrement complet, à l'identique

    if problems:
        raise LoadMappingError(problems)
    return values


# ---------------------------------------------------------------------------
# Catégories (D8, D9)
# ---------------------------------------------------------------------------


def _canonical(value: Any) -> str:
    return json.dumps(value, sort_keys=True, ensure_ascii=False)


def e4_format_problem(value: Mapping[str, Any]) -> str | None:
    """Format E4 de {raw, weekly, is_24_7} : 7 jours, plages {start, end, state} (D8, option B)."""
    weekly = value.get("weekly")
    if not isinstance(value.get("raw"), str) or not isinstance(value.get("is_24_7"), bool):
        return "raw ou is_24_7 absent ou mal formé"
    if not isinstance(weekly, dict) or set(weekly) != set(WEEKDAY_KEYS):
        return f"weekly doit contenir les 7 jours {list(WEEKDAY_KEYS)}"
    for day, intervals in weekly.items():
        if not isinstance(intervals, list) or not all(
            isinstance(interval, dict)
            and set(interval) == INTERVAL_KEYS
            and all(isinstance(v, str) for v in interval.values())
            for interval in intervals
        ):
            return f"weekly.{day} : plages {{start, end, state}} attendues"
    return None


def category_default_hours(publication: Publication) -> dict[str, dict[str, Any]]:
    """D8 : horaires supposés {raw, weekly, is_24_7} de chaque catégorie de categories.yaml.

    Option A (par défaut) : valeur publiée par E5.3 (places_enriched.json), unique pour la
    catégorie et de `raw` égal au repli de categories.yaml. Option B (secours) : pour une
    catégorie sans aucune valeur publiée, fallback_hours() avec la date de référence d'E5.3
    (reference_date() sur les lieux de places_enriched.json). Tout échec est un refus.
    """
    categories: CategoriesConfig = publication.categories
    published: dict[str, dict[str, dict[str, Any]]] = {}
    for place in publication.enriched_places:
        assumed = place["values"]["assumed_opening_hours"]
        if assumed["status"] == "present" and assumed["value"] is not None:
            values = published.setdefault(place["category"], {})
            values[_canonical(assumed["value"])] = assumed["value"]

    problems: list[str] = []
    result: dict[str, dict[str, Any]] = {}
    without_value: list[Category] = []
    for category in categories.by_priority():
        expected_raw = category.fallback_opening_hours.value
        values = published.get(category.code)
        if not values:
            without_value.append(category)
            continue
        if len(values) > 1:
            problems.append(
                f"catégorie {category.code} : {len(values)} horaires supposés distincts publiés "
                "par E5.3 (une seule valeur attendue)"
            )
            continue
        (value,) = values.values()
        if value.get("raw") != expected_raw:
            problems.append(
                f"catégorie {category.code} : horaires supposés publiés {value.get('raw')!r} "
                f"différents du repli de categories.yaml ({expected_raw!r})"
            )
            continue
        result[category.code] = copy.deepcopy(value)

    if without_value:
        problems.extend(_fallback(publication, categories, without_value, result))
    if problems:
        raise LoadMappingError(problems)
    return result


def _fallback(
    publication: Publication,
    categories: CategoriesConfig,
    without_value: list[Category],
    result: dict[str, dict[str, Any]],
) -> list[str]:
    """Option B de D8, seulement pour les catégories sans valeur publiée."""
    codes = ", ".join(category.code for category in without_value)
    try:
        reference = reference_date(list(publication.enriched_places))
    except HoursError as exc:
        return [f"catégories {codes} sans horaires supposés publiés ; secours impossible : {exc}"]
    try:
        fallbacks = fallback_hours(categories, reference)
    except EnrichHoursError as exc:
        return [f"catégories {codes} sans horaires supposés publiés ; secours refusé : {exc}"]
    problems = []
    for category in without_value:
        hours = fallbacks[category.code]
        value = {
            "raw": hours.raw,
            "weekly": copy.deepcopy(dict(hours.weekly or {})),
            "is_24_7": hours.is_24_7,
        }
        if problem := e4_format_problem(value):
            problems.append(
                f"catégorie {category.code} : secours non conforme au format E4 : {problem}"
            )
        elif value["raw"] != category.fallback_opening_hours.value:
            problems.append(
                f"catégorie {category.code} : secours de raw {value['raw']!r} inattendu"
            )
        else:
            result[category.code] = value
    return problems


def category_values(category: Category, default_hours: Mapping[str, Any]) -> dict[str, Any]:
    """Colonnes de categories depuis categories.yaml (D9) ; horaires par défaut selon D8."""
    return {
        "code": category.code,
        "name_fr": category.name_fr,
        "name_en": category.name_en,
        "icon": category.icon,
        "default_duration_min": category.estimated_defaults.visit_duration_min,
        "default_cost_mad": category.estimated_defaults.cost_mad,
        "default_opening_hours": copy.deepcopy(dict(default_hours)),
    }


# ---------------------------------------------------------------------------
# Plan de chargement
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class LoadPlan:
    """Tout ce qu'E6.3 écrit : ligne catalogue_loads, catégories et lieux (ordre des rangs)."""

    run_id: str
    catalogue_sha256: str
    enriched_sha256: str
    curation_sha256: str
    categories_sha256: str
    decisions_sha256: str | None
    places_count: int
    categories: tuple[dict[str, Any], ...]
    pois: tuple[dict[str, Any], ...]


def build_load_plan(publication: Publication) -> LoadPlan:
    """Convertit une publication contrôlée ; LoadMappingError avec tous les problèmes."""
    problems: list[str] = []
    pois: list[dict[str, Any]] = []
    for record in publication.places:
        try:
            pois.append(poi_values(record))
        except LoadMappingError as exc:
            problems.extend(exc.problems)
    try:
        default_hours = category_default_hours(publication)
    except LoadMappingError as exc:
        problems.extend(exc.problems)
        default_hours = {}
    if problems:
        raise LoadMappingError(problems)

    categories = tuple(
        category_values(category, default_hours[category.code])
        for category in publication.categories.by_priority()
    )
    return LoadPlan(
        run_id=publication.run_id,
        catalogue_sha256=publication.catalogue_sha256,
        enriched_sha256=publication.enriched_sha256,
        curation_sha256=publication.curation_sha256,
        categories_sha256=publication.categories_sha256,
        decisions_sha256=publication.decisions_sha256,
        places_count=len(publication.places),
        categories=categories,
        pois=tuple(sorted(pois, key=lambda poi: poi["rank"])),
    )
