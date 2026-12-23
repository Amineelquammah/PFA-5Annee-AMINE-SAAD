"""Lecture du catalogue : catégories, liste filtrée des lieux, détail d'un lieu.

Seuls les lieux actifs sont exposés. Les coordonnées sont relues par PostGIS (ST_X, ST_Y) et les
distances calculées sur le type geography (mètres).
"""

from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any

from geoalchemy2 import Geography, Geometry
from sqlalchemy import Select, and_, cast, func, not_, null, or_, select
from sqlalchemy.orm import Session, joinedload

from app.models import Category, Poi
from app.models.enums import KNOWN_HOURS_STATUSES, HoursStatus
from app.schemas.poi import (
    CategoryOut,
    CategoryRef,
    OpeningHoursOut,
    PoiDetail,
    PoiPage,
    PoiSummary,
    SourcedNumber,
)
from app.services.pricing import FACTUAL_ORIGINS, pricing


@dataclass(frozen=True)
class PoiFilters:
    categories: list[str] = field(default_factory=list)
    query: str | None = None
    max_cost_mad: float | None = None
    max_duration_min: int | None = None
    known_hours_only: bool = False
    latitude: float | None = None
    longitude: float | None = None
    radius_m: float | None = None
    ids: list[int] = field(default_factory=list)


def _point(latitude: float, longitude: float):
    return cast(func.ST_SetSRID(func.ST_MakePoint(longitude, latitude), 4326), Geography)


def _float(value: Decimal | float | None) -> float | None:
    return None if value is None else float(value)


def _sourced(value: Any, origin: Any, enriched: dict[str, Any], key: str) -> SourcedNumber | None:
    if value is None:
        return None
    basis = (enriched.get("values") or {}).get(key, {}).get("basis")
    return SourcedNumber(value=float(value), origin=origin and str(origin), basis=basis)


def _within_cost(max_cost_mad: float):
    """Coût maximal, avec les règles de app.services.pricing : un montant inconnu est conservé, sauf
    un lieu déclaré payant quand seul le gratuit est demandé."""
    paid = func.lower(func.trim(func.coalesce(Poi.tags["fee"].astext, ""))) == "yes"
    estimated = Poi.cost_origin.not_in(FACTUAL_ORIGINS)
    unknown = or_(
        Poi.estimated_cost_mad.is_(None),
        and_(paid, or_(estimated, Poi.estimated_cost_mad == 0)),
        and_(estimated, Poi.estimated_cost_mad == 0),
    )
    kept = and_(unknown, not_(paid)) if max_cost_mad == 0 else unknown
    return or_(kept, and_(not_(unknown), Poi.estimated_cost_mad <= max_cost_mad))


def list_categories(db: Session) -> list[CategoryOut]:
    counts = (
        select(Poi.category_id, func.count().label("n"))
        .where(Poi.is_active)
        .group_by(Poi.category_id)
        .subquery()
    )
    rows = db.execute(
        select(Category, func.coalesce(counts.c.n, 0))
        .outerjoin(counts, counts.c.category_id == Category.id)
        .order_by(Category.name_fr)
    ).all()
    return [
        CategoryOut(
            id=category.id,
            code=category.code,
            name_fr=category.name_fr,
            name_en=category.name_en,
            icon=category.icon,
            default_duration_min=category.default_duration_min,
            default_cost_mad=float(category.default_cost_mad),
            place_count=count,
        )
        for category, count in rows
    ]


def base_query(filters: PoiFilters) -> Select:
    lon = func.ST_X(cast(Poi.geom, Geometry))
    lat = func.ST_Y(cast(Poi.geom, Geometry))
    if filters.latitude is not None and filters.longitude is not None:
        distance = func.ST_Distance(Poi.geom, _point(filters.latitude, filters.longitude))
    else:
        distance = null()
    stmt = (
        select(Poi, lat.label("lat"), lon.label("lon"), distance.label("distance"))
        .join(Category, Category.id == Poi.category_id)
        .options(joinedload(Poi.category))
        .where(Poi.is_active)
    )
    if filters.categories:
        stmt = stmt.where(Category.code.in_(filters.categories))
    if filters.ids:
        stmt = stmt.where(Poi.id.in_(filters.ids))
    if filters.query:
        pattern = f"%{filters.query.strip()}%"
        stmt = stmt.where(
            or_(
                Poi.name.ilike(pattern),
                Poi.name_fr.ilike(pattern),
                Poi.name_ar.ilike(pattern),
                Category.name_fr.ilike(pattern),
                Poi.tags["cuisine"].astext.ilike(pattern),
            )
        )
    if filters.max_cost_mad is not None:
        stmt = stmt.where(_within_cost(filters.max_cost_mad))
    if filters.max_duration_min is not None:
        stmt = stmt.where(
            or_(
                Poi.visit_duration_min.is_(None),
                Poi.visit_duration_min <= filters.max_duration_min,
            )
        )
    if filters.known_hours_only:
        # Pas opening_hours IS NOT NULL : la colonne contient un null JSON quand ils sont absents.
        stmt = stmt.where(Poi.hours_status.in_(KNOWN_HOURS_STATUSES))
    if (
        filters.radius_m is not None
        and filters.latitude is not None
        and filters.longitude is not None
    ):
        stmt = stmt.where(
            func.ST_DWithin(Poi.geom, _point(filters.latitude, filters.longitude), filters.radius_m)
        )
    return stmt


def summary_values(poi: Poi, lat: float, lon: float, distance: Any) -> dict[str, Any]:
    enriched = poi.enriched or {}
    cost_status, cost = pricing(poi.estimated_cost_mad, poi.cost_origin, poi.tags)
    return {
        "id": poi.id,
        "place_id": poi.place_id,
        "name": poi.name,
        "name_fr": poi.name_fr,
        "name_ar": poi.name_ar,
        "category": CategoryRef(
            code=poi.category.code, name_fr=poi.category.name_fr, icon=poi.category.icon
        ),
        "latitude": lat,
        "longitude": lon,
        "cost_mad": _sourced(cost, poi.cost_origin, enriched, "cost_mad"),
        "cost_status": cost_status,
        "visit_duration_min": _sourced(
            poi.visit_duration_min, poi.duration_origin, enriched, "visit_duration_min"
        ),
        "hours_status": str(poi.hours_status),
        "rank": poi.rank,
        "rank_score": _float(poi.rank_score),
        "notoriety": _float(poi.osm_notoriety_proxy),
        "tourism_relevance": poi.tourism_relevance and str(poi.tourism_relevance),
        "distance_m": None if distance is None else round(float(distance), 1),
    }


def list_pois(
    db: Session, filters: PoiFilters, *, limit: int = 50, offset: int = 0, sort: str = "rank"
) -> PoiPage:
    stmt = base_query(filters)
    total = db.execute(select(func.count()).select_from(stmt.subquery())).scalar_one()
    if sort == "distance" and filters.latitude is not None and filters.longitude is not None:
        stmt = stmt.order_by("distance", Poi.id)
    elif sort == "name":
        stmt = stmt.order_by(Poi.name, Poi.id)
    else:
        stmt = stmt.order_by(Poi.rank.asc().nulls_last(), Poi.id)
    rows = db.execute(stmt.limit(limit).offset(offset)).unique().all()
    items = [PoiSummary(**summary_values(poi, lat, lon, d)) for poi, lat, lon, d in rows]
    return PoiPage(total=total, limit=limit, offset=offset, items=items)


def load_pois_by_ids(db: Session, ids: list[int]) -> list[PoiSummary]:
    """Lieux actifs demandés, dans l'ordre des identifiants fournis (absents ignorés)."""
    if not ids:
        return []
    rows = db.execute(base_query(PoiFilters(ids=ids))).unique().all()
    by_id = {poi.id: PoiSummary(**summary_values(poi, lat, lon, d)) for poi, lat, lon, d in rows}
    return [by_id[i] for i in ids if i in by_id]


def _opening_hours(poi: Poi) -> OpeningHoursOut | None:
    values = (poi.enriched or {}).get("values") or {}
    assumed = poi.assumed_opening_hours
    # Horaires OSM sans grille hebdomadaire unique (saisonniers) : seule la valeur brute existe.
    raw_only = bool(poi.opening_hours_raw) and (
        poi.hours_status is HoursStatus.OSM_PARSED or not assumed
    )
    if poi.opening_hours is not None or raw_only:
        return OpeningHoursOut(
            origin="osm",
            raw=poi.opening_hours_raw,
            weekly=poi.opening_hours,
            is_24_7=bool((values.get("opening_hours", {}).get("record") or {}).get("is_24_7")),
            basis=values.get("opening_hours", {}).get("basis"),
        )
    if assumed:
        return OpeningHoursOut(
            origin="assumed",
            raw=assumed.get("raw"),
            weekly=assumed.get("weekly"),
            is_24_7=bool(assumed.get("is_24_7")),
            basis=values.get("assumed_opening_hours", {}).get("basis"),
        )
    return None


def get_poi(db: Session, poi_id: int) -> PoiDetail | None:
    row = db.execute(base_query(PoiFilters(ids=[poi_id]))).unique().first()
    if row is None:
        return None
    poi, lat, lon, distance = row
    tags = poi.tags or {}
    return PoiDetail(
        **summary_values(poi, lat, lon, distance),
        description=poi.description_text,
        address=poi.address,
        opening_hours=_opening_hours(poi),
        data_quality=float(poi.data_quality),
        website=tags.get("website") or tags.get("contact:website"),
        phone=tags.get("phone") or tags.get("contact:phone"),
        wikipedia=tags.get("wikipedia"),
        cuisine=tags.get("cuisine"),
    )
