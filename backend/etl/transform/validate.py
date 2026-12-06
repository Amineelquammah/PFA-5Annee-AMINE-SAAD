"""Validation d'un élément OSM : candidat au catalogue, ou rejet motivé.

Un rejet n'est JAMAIS silencieux : il est écrit dans rejected.json avec son motif. Les motifs
distinguent une donnée MANQUANTE (le tag n'existe pas) d'une donnée INVALIDE (le tag existe mais
est inexploitable) et d'une EXCLUSION volontaire (lieu non visitable).

Ordre des contrôles (le premier motif rencontré est retenu) : structure, coordonnées, zone,
catégorie, cycle de vie, accès, nom. Les attributs facultatifs (horaires, site web…) ne
provoquent jamais de rejet : leur statut est enregistré.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from enum import StrEnum
from types import MappingProxyType
from typing import Any

from etl.settings import BBox, CategoriesConfig
from etl.transform.classify import classify
from etl.transform.geo import COORD_DECIMALS, coordinate_problem, inside_bbox
from etl.transform.names import (
    CleanName,
    NameIssue,
    build_name,
    clean_text,
    has_latin,
    match_key,
    only_generic_words,
)
from etl.transform.provenance import Attribute, FieldStatus, Provenance, SourceRef


class RejectReason(StrEnum):
    MALFORMED = "malformed"
    COORD_MISSING = "coord_missing"
    COORD_INVALID = "coord_invalid"
    OUTSIDE_AREA = "outside_area"
    NOT_CLASSIFIABLE = "not_classifiable"
    LIFECYCLE = "lifecycle"
    NOT_ACCESSIBLE = "not_accessible"
    NAME_MISSING = "name_missing"
    NAME_INVALID = "name_invalid"


# Nature de chaque motif : donnée manquante, donnée invalide ou exclusion volontaire.
REASON_KIND: Mapping[RejectReason, str] = MappingProxyType(
    {
        RejectReason.MALFORMED: "invalid",
        RejectReason.COORD_MISSING: "missing",
        RejectReason.COORD_INVALID: "invalid",
        RejectReason.OUTSIDE_AREA: "invalid",
        RejectReason.NOT_CLASSIFIABLE: "excluded",
        RejectReason.LIFECYCLE: "excluded",
        RejectReason.NOT_ACCESSIBLE: "excluded",
        RejectReason.NAME_MISSING: "missing",
        RejectReason.NAME_INVALID: "invalid",
    }
)

LIFECYCLE_PREFIXES = (
    "disused:", "abandoned:", "demolished:", "was:", "razed:", "destroyed:", "removed:",
    "construction:", "proposed:",
)  # fmt: skip
LIFECYCLE_FLAGS = ("disused", "abandoned", "demolished")
CLOSED_ACCESS = frozenset({"private", "no"})


@dataclass(frozen=True)
class RawEntry:
    """Élément OSM lu dans un ou plusieurs lots (coordonnées éventuellement absentes)."""

    source: SourceRef
    lat: float | None
    lon: float | None
    tags: Mapping[str, str]


@dataclass(frozen=True)
class Rejection:
    source: SourceRef
    reason: RejectReason
    detail: str
    category: str | None  # catégorie calculée, ou lot d'origine si le calcul n'a pas eu lieu
    raw_name: str | None
    tags: Mapping[str, str]

    def to_dict(self) -> dict[str, Any]:
        return {
            **self.source.to_dict(),
            "reason": self.reason.value,
            "kind": REASON_KIND[self.reason],
            "detail": self.detail,
            "category": self.category,
            "raw_name": self.raw_name,
            "tags": dict(sorted(self.tags.items())),
        }


@dataclass(frozen=True)
class Candidate:
    source: SourceRef
    category: str
    other_categories: tuple[str, ...]
    name: CleanName
    lat: float
    lon: float
    coord_source: str  # "node", "way_center" ou "relation_center"
    tags: Mapping[str, str]
    attributes: Mapping[str, Attribute]
    warnings: tuple[str, ...]

    @property
    def ref(self) -> str:
        return self.source.ref


# ---------------------------------------------------------------------------
# Attributs facultatifs
# ---------------------------------------------------------------------------

Check = Callable[[str], tuple[str | None, str | None]]  # valeur brute -> (valeur, problème)

_WEBSITE = re.compile(r"^(https?://)?([\w-]+\.)+[a-z]{2,}(:\d+)?([/?#]\S*)?$", re.IGNORECASE)
_PHONE_CHARS = re.compile(r"^[+\d\s().\-/]+$")
_EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
_WIKIDATA = re.compile(r"^Q[1-9]\d*$")
_WIKIPEDIA = re.compile(r"^[a-z][a-z-]{1,11}:\S.*$")


def _keep_raw(raw: str) -> tuple[str | None, str | None]:
    """Horaires : valeur BRUTE transmise telle quelle à E4 ; seul un tag vide est invalide."""
    return (raw, None) if raw.strip() else (None, "valeur vide")


def _text(raw: str) -> tuple[str | None, str | None]:
    value = clean_text(raw)
    return (value, None) if value else (None, "valeur vide")


def _pattern_list(pattern: re.Pattern[str], label: str) -> Check:
    def check(raw: str) -> tuple[str | None, str | None]:
        value = clean_text(raw)
        parts = [p.strip() for p in value.split(";")]
        if not value or not all(pattern.match(p) for p in parts):
            return None, f"{label} : format non reconnu"
        return value, None

    return check


def _phone(raw: str) -> tuple[str | None, str | None]:
    value = clean_text(raw)
    parts = [p.strip() for p in value.split(";")]
    for part in parts:
        digits = re.sub(r"\D", "", part)
        if not _PHONE_CHARS.match(part) or not 9 <= len(digits) <= 15:
            return None, "téléphone : format non reconnu"
    return (value, None) if value else (None, "valeur vide")


@dataclass(frozen=True)
class AttributeSpec:
    name: str
    tags: tuple[str, ...]  # tags OSM acceptés, par ordre de préférence
    check: Check


TRACKED_ATTRIBUTES: tuple[AttributeSpec, ...] = (
    AttributeSpec("opening_hours", ("opening_hours",), _keep_raw),
    AttributeSpec(
        "website", ("website", "contact:website", "url"), _pattern_list(_WEBSITE, "site")
    ),
    AttributeSpec("phone", ("phone", "contact:phone"), _phone),
    AttributeSpec("email", ("email", "contact:email"), _pattern_list(_EMAIL, "courriel")),
    AttributeSpec("wikidata", ("wikidata",), _pattern_list(_WIKIDATA, "wikidata")),
    AttributeSpec("wikipedia", ("wikipedia",), _pattern_list(_WIKIPEDIA, "wikipedia")),
    AttributeSpec("description", ("description:fr", "description", "description:en"), _text),
    AttributeSpec("fee", ("fee",), _text),
    AttributeSpec("charge", ("charge",), _text),
    AttributeSpec("cuisine", ("cuisine",), _text),
    AttributeSpec("street", ("addr:street",), _text),
)
TRACKED_TAGS = frozenset(tag for spec in TRACKED_ATTRIBUTES for tag in spec.tags)


def _attribute_from_tag(spec: AttributeSpec, tag: str, raw: str, prov: Provenance) -> Attribute:
    value, problem = spec.check(raw)
    status = FieldStatus.INVALID if problem else FieldStatus.PRESENT
    return Attribute(tag, value, raw, status, prov)


def build_attributes(tags: Mapping[str, str], source: SourceRef) -> Mapping[str, Attribute]:
    """Un attribut par spécification : présent, manquant ou invalide ; brut toujours conservé.

    Si plusieurs tags équivalents existent (website et contact:website), le premier dans l'ordre
    de préférence est retenu et les autres sont conservés comme alternatives.
    """
    prov = Provenance.from_osm(source)
    attributes = {}
    for spec in TRACKED_ATTRIBUTES:
        found = [_attribute_from_tag(spec, t, tags[t], prov) for t in spec.tags if t in tags]
        if not found:
            attributes[spec.name] = Attribute(None, None, None, FieldStatus.MISSING, prov)
            continue
        chosen, *others = found
        attributes[spec.name] = Attribute(
            chosen.tag,
            chosen.value,
            chosen.raw,
            chosen.status,
            prov,
            tuple(o.as_alternative() for o in others),
        )
    return MappingProxyType(attributes)


# ---------------------------------------------------------------------------
# Validation
# ---------------------------------------------------------------------------


def lifecycle_tags(tags: Mapping[str, str]) -> list[str]:
    found = [k for k in tags if k.startswith(LIFECYCLE_PREFIXES)]
    found += [f"{k}={tags[k]}" for k in LIFECYCLE_FLAGS if tags.get(k, "").strip() == "yes"]
    return sorted(found)


def _first_raw_name(tags: Mapping[str, str]) -> str | None:
    return next((tags[t] for t in ("name", "name:fr", "name:en", "name:ar") if t in tags), None)


def validate_entry(
    entry: RawEntry, categories: CategoriesConfig, area: BBox
) -> Candidate | Rejection:
    source, tags = entry.source, entry.tags
    batch_category = source.batches[0].category if source.batches else None

    def reject(reason: RejectReason, detail: str, category: str | None = None) -> Rejection:
        return Rejection(
            source, reason, detail, category or batch_category, _first_raw_name(tags), tags
        )

    if source.osm_type not in ("node", "way", "relation") or source.osm_id < 0:
        return reject(RejectReason.MALFORMED, "type ou identifiant OSM inexploitable")
    if entry.lat is None or entry.lon is None:
        return reject(RejectReason.COORD_MISSING, "aucune coordonnée (ni lat/lon, ni center)")
    if problem := coordinate_problem(entry.lat, entry.lon):
        return reject(RejectReason.COORD_INVALID, problem)
    if not inside_bbox(entry.lat, entry.lon, area):
        return reject(
            RejectReason.OUTSIDE_AREA,
            f"point ({entry.lat}, {entry.lon}) hors de la zone de collecte",
        )

    classification = classify(tags, categories)
    if classification.category is None:
        return reject(
            RejectReason.NOT_CLASSIFIABLE, "aucune règle de categories.yaml ne correspond"
        )
    category = classification.category

    if lifecycle := lifecycle_tags(tags):
        return reject(
            RejectReason.LIFECYCLE, "lieu disparu ou inactif : " + ", ".join(lifecycle), category
        )
    access = tags.get("access", "").strip().lower()
    if access in CLOSED_ACCESS:
        return reject(RejectReason.NOT_ACCESSIBLE, f"access={access}", category)

    name = build_name(tags, source.source)
    if isinstance(name, NameIssue):
        reason = (
            RejectReason.NAME_MISSING
            if name.status is FieldStatus.MISSING
            else RejectReason.NAME_INVALID
        )
        return reject(reason, name.detail, category)

    attributes = build_attributes(tags, source)
    warnings = []
    if source.osm_type != "node":
        warnings.append("approx_center")
    if not has_latin(name.display):
        warnings.append("no_latin_name")
    if only_generic_words(match_key(name.display)):
        warnings.append("generic_name")
    if source.batches and category not in {b.category for b in source.batches}:
        warnings.append("category_not_in_batches")
    warnings += [f"invalid_{n}" for n, a in attributes.items() if a.status is FieldStatus.INVALID]

    return Candidate(
        source=source,
        category=category,
        other_categories=classification.others,
        name=name,
        lat=round(entry.lat, COORD_DECIMALS),
        lon=round(entry.lon, COORD_DECIMALS),
        coord_source="node" if source.osm_type == "node" else f"{source.osm_type}_center",
        tags=tags,
        attributes=attributes,
        warnings=tuple(warnings),
    )
