"""Vérifie que les règles d'intégrité sont garanties par la base elle-même, pas par le code."""

from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
from sqlalchemy import func, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models import Category, Itinerary, ItineraryStop, Poi
from app.models.enums import CurationStatus, HoursStatus, OsmType, PoiSource
from app.models.poi import EMBEDDING_DIM

# Coordonnées réelles (WKT : longitude puis latitude).
JEMAA_EL_FNA = "SRID=4326;POINT(-7.98917 31.62583)"
KOUTOUBIA = "SRID=4326;POINT(-7.99361 31.62361)"


@pytest.fixture
def category(db_session: Session) -> Category:
    cat = Category(code="monument", name_fr="Monument", name_en="Monument", default_duration_min=45)
    db_session.add(cat)
    db_session.flush()
    return cat


def make_poi(category: Category, **overrides) -> Poi:
    values = {
        "osm_type": OsmType.NODE,
        "osm_id": 1,
        "name": "Place Jemaa el-Fna",
        "category": category,
        "geom": JEMAA_EL_FNA,
    }
    values.update(overrides)
    return Poi(**values)


def test_poi_defaults_are_applied(db_session: Session, category: Category) -> None:
    poi = make_poi(category)
    db_session.add(poi)
    db_session.flush()
    db_session.refresh(poi)

    assert poi.source is PoiSource.OSM
    assert poi.hours_status is HoursStatus.UNKNOWN
    assert poi.curation_status is CurationStatus.AUTO
    assert poi.is_active is True
    assert poi.tags == {}
    assert poi.created_at is not None


def test_geography_distance_is_computed_in_meters(db_session: Session, category: Category) -> None:
    db_session.add_all(
        [
            make_poi(category, osm_id=1, name="Jemaa el-Fna", geom=JEMAA_EL_FNA),
            make_poi(category, osm_id=2, name="Koutoubia", geom=KOUTOUBIA),
        ]
    )
    db_session.flush()

    koutoubia_geom = select(Poi.geom).where(Poi.osm_id == 2).scalar_subquery()
    distance = db_session.execute(
        select(func.ST_Distance(Poi.geom, koutoubia_geom)).where(Poi.osm_id == 1)
    ).scalar_one()

    # Environ 480 m entre les deux monuments.
    assert 400 < distance < 600


@pytest.mark.parametrize(
    "overrides",
    [
        pytest.param({"popularity_score": 1.5}, id="popularity>1"),
        pytest.param({"data_quality": -0.1}, id="quality<0"),
        pytest.param({"estimated_cost_mad": Decimal("-10")}, id="negative-cost"),
        pytest.param({"visit_duration_min": 0}, id="zero-duration"),
        pytest.param({"embedding": [0.1] * 10}, id="wrong-embedding-dim"),
        pytest.param({"osm_id": None}, id="osm-source-without-osm-id"),
    ],
)
def test_invalid_poi_is_rejected_by_database(
    db_session: Session, category: Category, overrides: dict
) -> None:
    db_session.add(make_poi(category, **overrides))
    with pytest.raises(IntegrityError):
        db_session.flush()


def test_valid_embedding_and_manual_poi_are_accepted(
    db_session: Session, category: Category
) -> None:
    db_session.add(make_poi(category, embedding=[0.0] * EMBEDDING_DIM))
    db_session.add(
        make_poi(category, source=PoiSource.MANUAL, osm_type=None, osm_id=None, name="Riad")
    )
    db_session.flush()


def test_same_osm_element_cannot_be_imported_twice(db_session: Session, category: Category) -> None:
    db_session.add_all([make_poi(category, osm_id=42), make_poi(category, osm_id=42)])
    with pytest.raises(IntegrityError):
        db_session.flush()


def test_enum_values_are_checked_by_database(db_session: Session, category: Category) -> None:
    with pytest.raises(IntegrityError):
        db_session.execute(
            text(
                "INSERT INTO pois (osm_type, osm_id, name, category_id, geom, hours_status) "
                "VALUES ('node', 7, 'X', :cat, ST_GeogFromText(:geom), 'sometimes')"
            ),
            {"cat": category.id, "geom": JEMAA_EL_FNA},
        )


def test_deleting_itinerary_cascades_to_stops_but_poi_is_protected(
    db_session: Session, category: Category
) -> None:
    poi = make_poi(category)
    start = datetime(2026, 12, 4, 9, 0, tzinfo=UTC)
    itinerary = Itinerary(
        start_geom=KOUTOUBIA,
        start_time=start,
        time_budget_min=240,
        budget_mad=Decimal("300"),
        routing_provider="haversine",
        total_distance_m=480,
        total_travel_s=400,
        total_visit_min=45,
        total_cost_mad=Decimal("0"),
        stops=[
            ItineraryStop(
                position=0,
                poi=poi,
                arrival_time=start + timedelta(minutes=7),
                departure_time=start + timedelta(minutes=52),
                leg_distance_m=480,
                leg_duration_s=400,
                hours_status=HoursStatus.UNKNOWN,
            )
        ],
    )
    db_session.add(itinerary)
    db_session.flush()

    # Un lieu utilisé par un itinéraire ne peut pas être supprimé (RESTRICT).
    with pytest.raises(IntegrityError), db_session.begin_nested():
        db_session.execute(text("DELETE FROM pois WHERE id = :id"), {"id": poi.id})

    # Supprimer l'itinéraire supprime ses étapes (CASCADE, au niveau SQL).
    db_session.execute(text("DELETE FROM itineraries WHERE id = :id"), {"id": itinerary.id})
    remaining = db_session.execute(text("SELECT count(*) FROM itinerary_stops")).scalar_one()
    assert remaining == 0
