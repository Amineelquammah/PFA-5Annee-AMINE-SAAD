"""Contrats d'API du catalogue : catégories et lieux.

Chaque valeur pratique (coût, durée, horaires) est accompagnée de son origine : `osm` (lue dans
OpenStreetMap), `estimated` (défaut de la catégorie), `assumed` (hypothèse) ou `manual`. L'API ne
présente jamais une estimation comme un fait (ADR 006, D6).
"""

from typing import Any

from pydantic import BaseModel

from app.services.pricing import CostStatus


class CategoryOut(BaseModel):
    id: int
    code: str
    name_fr: str
    name_en: str
    icon: str | None
    default_duration_min: int
    default_cost_mad: float
    place_count: int


class CategoryRef(BaseModel):
    code: str
    name_fr: str
    icon: str | None


class SourcedNumber(BaseModel):
    value: float
    origin: str | None
    basis: str | None = None


class OpeningHoursOut(BaseModel):
    """Horaires hebdomadaires (clés mo..su, plages {start, end, state}) et leur provenance.

    origin vaut `osm` pour des horaires OSM interprétés, `assumed` pour l'hypothèse de la
    catégorie (jamais présentée comme confirmée). weekly est nul quand les horaires OSM n'ont pas
    de grille hebdomadaire unique (horaires saisonniers) : raw porte alors la valeur OSM.
    """

    origin: str
    raw: str | None
    weekly: dict[str, list[dict[str, Any]]] | None
    is_24_7: bool = False
    basis: str | None = None


class PoiSummary(BaseModel):
    id: int
    place_id: str
    name: str
    name_fr: str | None
    name_ar: str | None
    category: CategoryRef
    latitude: float
    longitude: float
    cost_mad: SourcedNumber | None  # nul si cost_status vaut paid_unknown ou unknown
    cost_status: CostStatus
    visit_duration_min: SourcedNumber | None
    hours_status: str
    rank: int | None
    rank_score: float | None
    notoriety: float | None
    tourism_relevance: str | None
    distance_m: float | None = None


class PoiDetail(PoiSummary):
    description: str | None
    address: dict[str, Any] | None
    opening_hours: OpeningHoursOut | None
    data_quality: float
    website: str | None
    phone: str | None
    wikipedia: str | None
    cuisine: str | None


class PoiPage(BaseModel):
    total: int
    limit: int
    offset: int
    items: list[PoiSummary]
