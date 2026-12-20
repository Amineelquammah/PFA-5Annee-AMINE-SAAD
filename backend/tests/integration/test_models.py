"""Vérifie que les règles d'intégrité sont garanties par la base elle-même, pas par le code."""

from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
from sqlalchemy import func, select, text
from sqlalchemy.engine import Engine
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models import CatalogueLoad, Category, Itinerary, ItineraryStop, Poi
from app.models.enums import (
    CoordPrecision,
    CurationStatus,
    HoursStatus,
    OsmType,
    PoiSource,
    SelectionPhase,
    TourismRelevance,
    ValueOrigin,
)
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
    """Lieu OSM actif et valide ; place_id déduit de osm_type/osm_id, rang = osm_id par défaut."""
    values = {
        "osm_type": OsmType.NODE,
        "osm_id": 1,
        "name": "Place Jemaa el-Fna",
        "category": category,
        "geom": JEMAA_EL_FNA,
        "coord_precision": CoordPrecision.EXACT,
        "enriched": {},
        "rank_in_category": 1,
        "phase": SelectionPhase.TARGET,
    }
    values.update(overrides)
    if "place_id" not in values:
        values["place_id"] = f"osm:{values['osm_type']}/{values['osm_id']}"
    if "rank" not in values:
        values["rank"] = values["osm_id"]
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
        pytest.param(
            {"osm_id": None, "place_id": "osm:node/1", "rank": 1}, id="osm-source-without-osm-id"
        ),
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
        make_poi(
            category,
            source=PoiSource.MANUAL,
            osm_type=None,
            osm_id=None,
            place_id="manual:riad",
            rank=2,
            name="Riad",
        )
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


# ---------------------------------------------------------------------------
# Migration n° 2 (ADR 007) : identifiant, provenance, scores, sélection
# ---------------------------------------------------------------------------


def violated_constraint(error: pytest.ExceptionInfo[IntegrityError]) -> str | None:
    """Nom de la contrainte violée, tel que PostgreSQL le rapporte."""
    return error.value.orig.diag.constraint_name


def assert_rejected(session: Session, constraint: str) -> None:
    """Le flush échoue sur la contrainte attendue (et non sur une autre)."""
    with pytest.raises(IntegrityError) as error, session.begin_nested():
        session.flush()
    assert violated_constraint(error) == constraint


@pytest.mark.parametrize(
    ("overrides", "constraint"),
    [
        pytest.param({"place_id": "osm:node/2"}, "ck_pois_place_id_osm", id="osm-id-different"),
        pytest.param({"place_id": "osm:way/1"}, "ck_pois_place_id_osm", id="osm-type-different"),
        pytest.param({"place_id": "manual:x"}, "ck_pois_place_id_osm", id="manual-prefix-for-osm"),
        pytest.param({"rank": None}, "ck_pois_selection_state", id="active-without-rank"),
        pytest.param({"phase": None}, "ck_pois_selection_state", id="active-without-phase"),
        pytest.param(
            {"rank_in_category": None}, "ck_pois_selection_state", id="active-without-cat-rank"
        ),
        pytest.param({"is_active": False}, "ck_pois_selection_state", id="inactive-with-rank"),
        pytest.param({"rank": 0}, "ck_pois_rank_positive", id="rank-zero"),
        pytest.param({"rank_in_category": 0}, "ck_pois_rank_in_category_positive", id="cat-rank-0"),
        pytest.param(
            {"estimated_cost_mad": Decimal("50")}, "ck_pois_cost_origin_consistency", id="cost-only"
        ),
        pytest.param(
            {"cost_origin": ValueOrigin.ESTIMATED},
            "ck_pois_cost_origin_consistency",
            id="cost-origin-only",
        ),
        pytest.param(
            {"visit_duration_min": 60}, "ck_pois_duration_origin_consistency", id="duration-only"
        ),
        pytest.param(
            {"duration_origin": ValueOrigin.ESTIMATED},
            "ck_pois_duration_origin_consistency",
            id="duration-origin-only",
        ),
        pytest.param({"rank_score": Decimal("1.5")}, "ck_pois_rank_score_range", id="rank-score>1"),
        pytest.param(
            {"osm_notoriety_proxy": Decimal("-0.1")},
            "ck_pois_osm_notoriety_proxy_range",
            id="notoriety<0",
        ),
        pytest.param(
            {"data_quality": Decimal("1.000001")}, "ck_pois_data_quality_range", id="quality>1"
        ),
    ],
)
def test_new_poi_constraints_reject_invalid_rows(
    db_session: Session, category: Category, overrides: dict, constraint: str
) -> None:
    db_session.add(make_poi(category, **overrides))
    assert_rejected(db_session, constraint)


@pytest.mark.parametrize("column", ["place_id", "coord_precision", "enriched"])
def test_required_poi_columns_are_not_null(
    db_session: Session, category: Category, column: str
) -> None:
    poi = make_poi(category)
    db_session.add(poi)
    db_session.flush()
    with pytest.raises(IntegrityError) as error, db_session.begin_nested():
        db_session.execute(text(f"UPDATE pois SET {column} = NULL WHERE id = :id"), {"id": poi.id})
    assert error.value.orig.sqlstate == "23502"  # not_null_violation


@pytest.mark.parametrize(
    ("column", "constraint"),
    [
        ("coord_precision", "ck_pois_coord_precision"),
        ("cost_origin", "ck_pois_cost_origin"),
        ("duration_origin", "ck_pois_duration_origin"),
        ("tourism_relevance", "ck_pois_tourism_relevance"),
        ("phase", "ck_pois_selection_phase"),
    ],
)
def test_new_enum_values_are_checked_by_database(
    db_session: Session, category: Category, column: str, constraint: str
) -> None:
    poi = make_poi(category)
    db_session.add(poi)
    db_session.flush()
    with pytest.raises(IntegrityError) as error, db_session.begin_nested():
        db_session.execute(
            text(f"UPDATE pois SET {column} = 'sometimes' WHERE id = :id"), {"id": poi.id}
        )
    assert violated_constraint(error) == constraint


def test_place_id_is_unique(db_session: Session, category: Category) -> None:
    manual = {"source": PoiSource.MANUAL, "osm_type": None, "osm_id": None}
    db_session.add_all(
        [
            make_poi(category, **manual, place_id="manual:riad", rank=1),
            make_poi(category, **manual, place_id="manual:riad", rank=2),
        ]
    )
    assert_rejected(db_session, "uq_pois_place_id")


def test_manual_place_id_prefix_is_allowed_but_not_required(
    db_session: Session, category: Category
) -> None:
    manual = {"source": PoiSource.MANUAL, "osm_type": None, "osm_id": None}
    db_session.add_all(
        [
            make_poi(category, **manual, place_id="manual:riad-yasmine", rank=1),
            make_poi(category, **manual, place_id="riad-sans-prefixe", rank=2),
        ]
    )
    db_session.flush()


def test_inactive_pois_without_selection_are_accepted(
    db_session: Session, category: Category
) -> None:
    unselected = {"is_active": False, "rank": None, "rank_in_category": None, "phase": None}
    db_session.add_all(
        [
            make_poi(category, osm_id=1, **unselected),
            make_poi(category, osm_id=2, **unselected),
        ]
    )
    db_session.flush()
    count = db_session.execute(text("SELECT count(*) FROM pois WHERE rank IS NULL")).scalar_one()
    assert count == 2


def test_catalogue_values_are_stored_exactly(db_session: Session, category: Category) -> None:
    address = {"street": "Rue Riad Zitoun el Jdid", "postcode": "40000"}
    enriched = {"place_id": "osm:node/1", "selection": {"rank": 1, "phase": "target"}}
    poi = make_poi(
        category,
        coord_precision=CoordPrecision.APPROX_CENTER,
        address=address,
        assumed_opening_hours={"raw": "24/7", "weekly": {}, "is_24_7": True},
        estimated_cost_mad=Decimal("70"),
        cost_origin=ValueOrigin.ESTIMATED,
        visit_duration_min=45,
        duration_origin=ValueOrigin.ESTIMATED,
        data_quality=Decimal("0.925"),
        rank_score=Decimal("0.521875"),
        osm_notoriety_proxy=Decimal("0.85"),
        tourism_relevance=TourismRelevance.PRIMARY,
        enriched=enriched,
    )
    db_session.add(poi)
    db_session.flush()
    db_session.expire_all()

    stored = db_session.get(Poi, poi.id)
    assert stored is not None
    assert stored.rank_score == Decimal("0.521875")  # NUMERIC(7,6) : aucune perte binaire
    assert stored.data_quality == Decimal("0.925000")
    assert stored.osm_notoriety_proxy == Decimal("0.850000")
    assert stored.address == address  # éléments présents uniquement, jamais complétés
    assert stored.enriched == enriched
    assert stored.coord_precision is CoordPrecision.APPROX_CENTER
    assert stored.tourism_relevance is TourismRelevance.PRIMARY
    assert stored.catalogue_load_id is None
    assert stored.popularity_score == 0


def make_load(**overrides) -> CatalogueLoad:
    values = {
        "run_id": "20261206T121825Z",
        "catalogue_sha256": "a" * 64,
        "enriched_sha256": "b" * 64,
        "curation_sha256": "c" * 64,
        "categories_sha256": "d" * 64,
        "places_count": 170,
    }
    values.update(overrides)
    return CatalogueLoad(**values)


def test_catalogue_load_defaults(db_session: Session) -> None:
    load = make_load()
    db_session.add(load)
    db_session.flush()
    db_session.refresh(load)

    assert (load.inserted, load.updated, load.reactivated, load.deactivated) == (0, 0, 0, 0)
    assert load.loaded_at is not None
    assert load.decisions_sha256 is None


@pytest.mark.parametrize("column", ["run_id", "catalogue_sha256", "places_count", "loaded_at"])
def test_catalogue_load_required_columns(db_session: Session, column: str) -> None:
    load = make_load()
    db_session.add(load)
    db_session.flush()
    with pytest.raises(IntegrityError) as error, db_session.begin_nested():
        db_session.execute(
            text(f"UPDATE catalogue_loads SET {column} = NULL WHERE id = :id"), {"id": load.id}
        )
    assert error.value.orig.sqlstate == "23502"


def test_referenced_catalogue_load_cannot_be_deleted(
    db_session: Session, category: Category
) -> None:
    load = make_load()
    db_session.add(load)
    db_session.flush()
    db_session.add(make_poi(category, catalogue_load_id=load.id))
    db_session.flush()

    with pytest.raises(IntegrityError) as error, db_session.begin_nested():
        db_session.execute(text("DELETE FROM catalogue_loads WHERE id = :id"), {"id": load.id})
    assert violated_constraint(error) == "fk_pois_catalogue_load_id_catalogue_loads"


def test_duplicate_rank_is_only_checked_when_constraints_are_enforced(
    db_session: Session, category: Category
) -> None:
    """Contrainte différée : l'instruction passe, la vérification a lieu au COMMIT.

    db_session ne valide jamais sa transaction ; SET CONSTRAINTS ... IMMEDIATE déclenche la même
    vérification que le COMMIT. Les vrais COMMIT sont testés plus bas (committed_engine).
    """
    db_session.add_all([make_poi(category, osm_id=1, rank=7), make_poi(category, osm_id=2, rank=7)])
    db_session.flush()  # aucune erreur : vérification différée

    with pytest.raises(IntegrityError) as error, db_session.begin_nested():
        db_session.execute(text("SET CONSTRAINTS uq_pois_rank IMMEDIATE"))
    assert violated_constraint(error) == "uq_pois_rank"


# ---------------------------------------------------------------------------
# Transactions réellement validées (COMMIT) : unicité différée de rank et UPSERT
# ---------------------------------------------------------------------------

INSERT_CATEGORY = text(
    "INSERT INTO categories (code, name_fr, name_en, default_duration_min) "
    "VALUES ('monument', 'Monument', 'Monument', 45) RETURNING id"
)
UPSERT_POI = text(
    """
    INSERT INTO pois (place_id, source, osm_type, osm_id, name, category_id, geom,
                      coord_precision, enriched, rank, rank_in_category, phase)
    VALUES (:place_id, 'osm', 'node', :osm_id, :name, :category_id,
            ST_GeogFromText(:geom), 'exact', '{}'::jsonb, :rank, 1, 'target')
    ON CONFLICT (place_id) DO UPDATE
        SET name = EXCLUDED.name, rank = EXCLUDED.rank, is_active = true
    """
)


def upsert(connection, category_id: int, osm_id: int, rank: int, name: str = "Lieu") -> None:
    connection.execute(
        UPSERT_POI,
        {
            "place_id": f"osm:node/{osm_id}",
            "osm_id": osm_id,
            "name": name,
            "category_id": category_id,
            "geom": JEMAA_EL_FNA,
            "rank": rank,
        },
    )


def ranks(connection) -> dict[str, int]:
    rows = connection.execute(text("SELECT place_id, rank FROM pois ORDER BY place_id"))
    return dict(rows.all())


@pytest.fixture
def two_committed_pois(committed_engine: Engine) -> int:
    """Deux lieux actifs validés en base : osm:node/1 au rang 1, osm:node/2 au rang 2."""
    with committed_engine.begin() as connection:
        category_id = connection.execute(INSERT_CATEGORY).scalar_one()
        upsert(connection, category_id, 1, 1)
        upsert(connection, category_id, 2, 2)
    return category_id


def test_active_pois_can_swap_ranks_in_one_transaction(
    committed_engine: Engine, two_committed_pois: int
) -> None:
    with committed_engine.begin() as connection:
        connection.execute(text("UPDATE pois SET rank = 2 WHERE place_id = 'osm:node/1'"))
        connection.execute(text("UPDATE pois SET rank = 1 WHERE place_id = 'osm:node/2'"))
    # COMMIT accepté : l'unicité n'est vérifiée qu'à la fin de la transaction.

    with committed_engine.connect() as connection:
        assert ranks(connection) == {"osm:node/1": 2, "osm:node/2": 1}


def test_duplicate_rank_is_rejected_at_commit(
    committed_engine: Engine, two_committed_pois: int
) -> None:
    connection = committed_engine.connect()
    try:
        transaction = connection.begin()
        # L'instruction passe : la contrainte est différée.
        connection.execute(text("UPDATE pois SET rank = 1 WHERE place_id = 'osm:node/2'"))
        with pytest.raises(IntegrityError) as error:
            transaction.commit()
        assert violated_constraint(error) == "uq_pois_rank"
    finally:
        connection.close()

    with committed_engine.connect() as connection:
        assert ranks(connection) == {"osm:node/1": 1, "osm:node/2": 2}  # transaction annulée


def test_upsert_on_place_id_works_with_deferred_rank_constraint(
    committed_engine: Engine, two_committed_pois: int
) -> None:
    with committed_engine.begin() as connection:
        # Rangs échangés par UPSERT, et un nouveau lieu inséré : arbitre = uq_pois_place_id.
        upsert(connection, two_committed_pois, 1, 2, name="Renommé")
        upsert(connection, two_committed_pois, 2, 1)
        upsert(connection, two_committed_pois, 3, 3)

    with committed_engine.connect() as connection:
        assert ranks(connection) == {"osm:node/1": 2, "osm:node/2": 1, "osm:node/3": 3}
        ids = connection.execute(text("SELECT count(DISTINCT id) FROM pois")).scalar_one()
        name = connection.execute(
            text("SELECT name FROM pois WHERE place_id = 'osm:node/1'")
        ).scalar_one()
    assert ids == 3
    assert name == "Renommé"
