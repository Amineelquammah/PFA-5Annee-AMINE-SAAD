"""Traçabilité : d'où vient chaque valeur, et quand a-t-elle été collectée.

En E3, toutes les valeurs ont l'origine `osm`. Les autres origines sont déclarées dès maintenant
pour que l'enrichissement manuel ou externe (étapes ultérieures) n'oblige pas à changer le format :
- `manual`    : saisie humaine vérifiée ;
- `external`  : autre jeu de données (ex. OpenTripMap), jamais intégré en E3 ;
- `estimated` : valeur par défaut ESTIMÉE (categories.yaml), jamais appliquée en E3 ;
- `assumed`   : horaires SUPPOSÉS (categories.yaml), jamais appliqués en E3.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any


class Origin(StrEnum):
    OSM = "osm"
    MANUAL = "manual"
    EXTERNAL = "external"
    ESTIMATED = "estimated"
    ASSUMED = "assumed"


class FieldStatus(StrEnum):
    PRESENT = "present"  # valeur exploitable
    MISSING = "missing"  # aucun tag : la donnée n'existe pas dans OSM
    INVALID = "invalid"  # tag présent mais inexploitable (vide, format incorrect) ; brut conservé


@dataclass(frozen=True)
class BatchRef:
    """Un lot de la collecte E2 où l'élément a été trouvé, avec ses propres dates."""

    category: str
    retrieved_at: str | None  # date de la requête Overpass (fetched_at du manifeste)
    osm_data_as_of: str | None  # fraîcheur des données OSM (osm3s.timestamp_osm_base)

    def to_dict(self) -> dict[str, Any]:
        return {
            "batch": self.category,
            "retrieved_at": self.retrieved_at,
            "osm_data_as_of": self.osm_data_as_of,
        }


@dataclass(frozen=True)
class SourceRef:
    """Élément OSM source. Un élément présent dans plusieurs lots garde les dates de CHAQUE lot."""

    osm_type: str
    osm_id: int
    batches: tuple[BatchRef, ...] = ()

    @property
    def ref(self) -> str:
        return f"{self.osm_type}/{self.osm_id}"

    @property
    def source(self) -> str:
        return f"osm:{self.ref}"

    def to_dict(self) -> dict[str, Any]:
        return {"ref": self.ref, "batches": [b.to_dict() for b in self.batches]}


@dataclass(frozen=True)
class Provenance:
    origin: Origin
    source: str  # "osm:node/123", plus tard "manual:…" ou "opentripmap:…"
    collections: tuple[BatchRef, ...] = ()

    @classmethod
    def from_osm(cls, source: SourceRef) -> Provenance:
        return cls(Origin.OSM, source.source, source.batches)

    def to_dict(self) -> dict[str, Any]:
        return {
            "origin": self.origin.value,
            "source": self.source,
            "collections": [c.to_dict() for c in self.collections],
        }


@dataclass(frozen=True)
class AltValue:
    """Valeur d'une autre source pour le même attribut, NON retenue mais conservée."""

    tag: str | None
    value: str | None
    raw: str | None
    status: FieldStatus
    provenance: Provenance

    def to_dict(self) -> dict[str, Any]:
        return {
            "tag": self.tag,
            "value": self.value,
            "raw": self.raw,
            "status": self.status.value,
            "provenance": self.provenance.to_dict(),
        }


@dataclass(frozen=True)
class Attribute:
    tag: str | None  # tag OSM lu (ex. "contact:website"), None si manquant
    value: str | None  # valeur normalisée ; None si manquante ou invalide
    raw: str | None  # valeur OSM d'origine, toujours conservée
    status: FieldStatus
    provenance: Provenance
    alternatives: tuple[AltValue, ...] = field(default=())

    def as_alternative(self) -> AltValue:
        return AltValue(self.tag, self.value, self.raw, self.status, self.provenance)

    def to_dict(self) -> dict[str, Any]:
        return {
            "tag": self.tag,
            "value": self.value,
            "raw": self.raw,
            "status": self.status.value,
            "provenance": self.provenance.to_dict(),
            "alternatives": [a.to_dict() for a in self.alternatives],
        }
