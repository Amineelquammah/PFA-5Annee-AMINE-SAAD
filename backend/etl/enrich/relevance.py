"""E5.4 : pertinence touristique de chaque lieu (docs/adr/006, D1).

La pertinence est calculée uniquement à partir de la catégorie et des tags OSM observés, sans
information inventée. Elle ne dépend ni de la qualité, ni de osm_notoriety_proxy, ni des décisions
humaines : une exclusion humaine (E5.5) est enregistrée à part et ne modifie pas cette valeur.

Règles, appliquées dans cet ordre :
1. not_relevant : tag access=private ou access=no (lieu fermé au public) ;
2. service      : catégorie restaurant ou cafe (pause pendant l'itinéraire) ;
3. primary      : autre catégorie avec au moins un signal touristique explicite :
                  tourism ∈ {attraction, museum, gallery, viewpoint}, un tag historic,
                  un tag heritage*, wikidata ou wikipedia ;
4. secondary    : autre catégorie sans signal explicite.
access=customers (visiteurs payants, palais Bahia) n'est pas un motif d'exclusion.
Les enregistrements E3/E4 ne sont jamais modifiés.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, Literal

from etl.enrich.schema import EnrichInputs, JoinedPlace

RelevanceValue = Literal["primary", "secondary", "service", "not_relevant"]

CLOSED_ACCESS_VALUES: frozenset[str] = frozenset({"private", "no"})
SERVICE_CATEGORIES: frozenset[str] = frozenset({"restaurant", "cafe"})
TOURISM_VALUES: frozenset[str] = frozenset({"attraction", "museum", "gallery", "viewpoint"})
HISTORIC_KEY = "historic"
HERITAGE_PREFIX = "heritage"
REFERENCE_ATTRIBUTES: tuple[str, ...] = ("wikidata", "wikipedia")


class EnrichRelevanceError(Exception):
    """Enregistrement E3 inattendu (tags ou attributs mal formés)."""


@dataclass(frozen=True)
class TourismRelevance:
    """Pertinence touristique d'un lieu et signaux observés qui la justifient."""

    place_id: str
    value: RelevanceValue
    signals: tuple[str, ...]

    def to_dict(self) -> dict[str, Any]:
        return {"value": self.value, "signals": list(self.signals)}


# ---------------------------------------------------------------------------
# Lecture des tags et attributs E3 (partagée avec scoring.py)
# ---------------------------------------------------------------------------


def place_tags(place: JoinedPlace) -> Mapping[str, str]:
    tags = place.place.get("tags")
    if not isinstance(tags, Mapping):
        raise EnrichRelevanceError(f"{place.place_id} : tags absents ou mal formés")
    return tags


def attribute_present(place: JoinedPlace, name: str) -> bool:
    """Vrai si E3 a validé l'attribut (statut « present »), faux si « invalid » ou « missing »."""
    attributes = place.place.get("attributes")
    if not isinstance(attributes, Mapping):
        raise EnrichRelevanceError(f"{place.place_id} : attributs absents ou mal formés")
    attribute = attributes.get(name)
    return isinstance(attribute, Mapping) and attribute.get("status") == "present"


def heritage_keys(tags: Mapping[str, str]) -> tuple[str, ...]:
    """Clés heritage* (heritage, heritage:operator…), triées."""
    return tuple(sorted(key for key in tags if key.startswith(HERITAGE_PREFIX)))


def tourism_signals(place: JoinedPlace) -> tuple[str, ...]:
    """Signaux touristiques explicites observés, dans un ordre fixe."""
    tags = place_tags(place)
    signals: list[str] = []
    if tags.get("tourism") in TOURISM_VALUES:
        signals.append(f"tourism={tags['tourism']}")
    if HISTORIC_KEY in tags:
        signals.append(f"{HISTORIC_KEY}={tags[HISTORIC_KEY]}")
    signals += [f"{key}={tags[key]}" for key in heritage_keys(tags)]
    signals += [name for name in REFERENCE_ATTRIBUTES if attribute_present(place, name)]
    return tuple(signals)


# ---------------------------------------------------------------------------
# Pertinence
# ---------------------------------------------------------------------------


def tourism_relevance(place: JoinedPlace) -> TourismRelevance:
    """Pertinence touristique d'un lieu (voir les règles en tête de module)."""
    access = place_tags(place).get("access")
    if access in CLOSED_ACCESS_VALUES:
        return TourismRelevance(place.place_id, "not_relevant", (f"access={access}",))
    if place.category in SERVICE_CATEGORIES:
        return TourismRelevance(place.place_id, "service", (f"category={place.category}",))
    if signals := tourism_signals(place):
        return TourismRelevance(place.place_id, "primary", signals)
    return TourismRelevance(place.place_id, "secondary", (f"category={place.category}",))


def compute_relevance(inputs: EnrichInputs) -> tuple[TourismRelevance, ...]:
    """Pertinence de chaque lieu, dans l'ordre des place_id ; aucun lieu n'est omis."""
    return tuple(tourism_relevance(place) for place in inputs.places)


def relevance_rules() -> list[dict[str, Any]]:
    """Règles appliquées, dans l'ordre, pour l'en-tête « scoring » de places_enriched.json."""
    return [
        {"value": "not_relevant", "rule": "access ∈ " + _listing(CLOSED_ACCESS_VALUES)},
        {"value": "service", "rule": "category ∈ " + _listing(SERVICE_CATEGORIES)},
        {
            "value": "primary",
            "rule": (
                f"tourism ∈ {_listing(TOURISM_VALUES)} ou tag {HISTORIC_KEY} "
                f"ou tag {HERITAGE_PREFIX}* ou {' ou '.join(REFERENCE_ATTRIBUTES)}"
            ),
        },
        {"value": "secondary", "rule": "aucun signal touristique explicite"},
    ]


def _listing(values: frozenset[str]) -> str:
    return "{" + ", ".join(sorted(values)) + "}"
