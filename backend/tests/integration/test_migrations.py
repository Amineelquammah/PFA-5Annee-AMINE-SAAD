from collections.abc import Iterator

import pytest
from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.config import Config
from alembic.runtime.migration import MigrationContext
from sqlalchemy import inspect, text
from sqlalchemy.engine import Engine
from sqlalchemy.exc import DBAPIError

from app.core.alembic_utils import include_object
from app.models import Base

APP_TABLES = {"categories", "pois", "itineraries", "itinerary_stops", "catalogue_loads"}
INITIAL_REVISION = "77e63fbd415c"
CATALOGUE_REVISION = "de869bf5c517"
NEW_POI_COLUMNS = {
    "place_id",
    "coord_precision",
    "assumed_opening_hours",
    "cost_origin",
    "duration_origin",
    "rank_score",
    "osm_notoriety_proxy",
    "tourism_relevance",
    "rank",
    "rank_in_category",
    "phase",
    "enriched",
    "catalogue_load_id",
}


def test_migrations_upgrade_and_downgrade_cleanly(engine: Engine, alembic_config: Config) -> None:
    command.downgrade(alembic_config, "base")
    assert not APP_TABLES & set(inspect(engine).get_table_names())

    command.upgrade(alembic_config, "head")
    assert set(inspect(engine).get_table_names()) >= APP_TABLES


def test_models_and_migrations_are_in_sync(engine: Engine) -> None:
    """Détecte un modèle modifié sans migration correspondante."""
    with engine.connect() as connection:
        context = MigrationContext.configure(
            connection, opts={"compare_type": True, "include_object": include_object}
        )
        differences = compare_metadata(context, Base.metadata)

    assert differences == []


def test_postgis_extensions_and_indexes_exist(engine: Engine) -> None:
    with engine.connect() as connection:
        extensions = set(connection.execute(text("SELECT extname FROM pg_extension")).scalars())
        indexes = dict(
            connection.execute(
                text("SELECT indexname, indexdef FROM pg_indexes WHERE tablename = 'pois'")
            ).all()
        )

    assert {"postgis", "pg_trgm"} <= extensions
    assert "USING gist" in indexes["idx_pois_geom"]
    assert "gin_trgm_ops" in indexes["ix_pois_name_trgm"]


def current_revision(eng: Engine) -> str:
    with eng.connect() as connection:
        return connection.execute(text("SELECT version_num FROM alembic_version")).scalar_one()


def column_types(eng: Engine) -> dict[str, str]:
    with eng.connect() as connection:
        rows = connection.execute(
            text(
                "SELECT column_name, data_type FROM information_schema.columns "
                "WHERE table_schema = current_schema() AND table_name = 'pois'"
            )
        )
        return dict(rows.all())


@pytest.fixture
def restore_head(alembic_config: Config) -> Iterator[None]:
    """Remet la base de test en head après un test qui change de révision, même en cas d'échec."""
    yield
    command.upgrade(alembic_config, "head")


def test_catalogue_migration_round_trip(
    engine: Engine, alembic_config: Config, restore_head: None
) -> None:
    command.downgrade(alembic_config, INITIAL_REVISION)
    assert current_revision(engine) == INITIAL_REVISION
    types = column_types(engine)
    assert not NEW_POI_COLUMNS & set(types)
    assert types["address"] == "character varying"
    assert types["data_quality"] == "real"
    assert "catalogue_loads" not in inspect(engine).get_table_names()

    command.upgrade(alembic_config, "head")
    assert current_revision(engine) == CATALOGUE_REVISION
    types = column_types(engine)
    assert set(types) >= NEW_POI_COLUMNS
    assert types["address"] == "jsonb"
    assert types["data_quality"] == "numeric"


def test_rank_uniqueness_is_deferred_and_place_id_is_not(engine: Engine) -> None:
    with engine.connect() as connection:
        rows = connection.execute(
            text(
                "SELECT conname, condeferrable, condeferred FROM pg_constraint "
                "WHERE conname IN ('uq_pois_rank', 'uq_pois_place_id')"
            )
        )
        constraints = {name: (deferrable, deferred) for name, deferrable, deferred in rows}

    assert constraints == {"uq_pois_rank": (True, True), "uq_pois_place_id": (False, False)}


def test_new_indexes_exist(engine: Engine) -> None:
    with engine.connect() as connection:
        indexes = dict(
            connection.execute(
                text("SELECT indexname, indexdef FROM pg_indexes WHERE tablename = 'pois'")
            ).all()
        )

    assert "(category_id, is_active)" in indexes["ix_pois_category_id_is_active"]
    assert "UNIQUE" in indexes["uq_pois_place_id"]
    assert "UNIQUE" in indexes["uq_pois_rank"]
    assert {"idx_pois_geom", "ix_pois_name_trgm", "ix_pois_category_id"} <= set(indexes)


INSERT_CATEGORY = text(
    "INSERT INTO categories (code, name_fr, name_en, default_duration_min) "
    "VALUES ('monument', 'Monument', 'Monument', 45) RETURNING id"
)


def test_downgrade_is_refused_when_pois_is_not_empty(
    committed_engine: Engine, alembic_config: Config, restore_head: None
) -> None:
    with committed_engine.begin() as connection:
        category_id = connection.execute(INSERT_CATEGORY).scalar_one()
        connection.execute(
            text(
                "INSERT INTO pois (place_id, osm_type, osm_id, name, category_id, geom, "
                "coord_precision, address, enriched, rank, rank_in_category, phase) "
                "VALUES ('osm:node/1', 'node', 1, 'Lieu', :category_id, "
                "ST_GeogFromText('SRID=4326;POINT(-7.98917 31.62583)'), 'exact', "
                "'{\"street\": \"Derb\"}'::jsonb, '{}'::jsonb, 1, 1, 'target')"
            ),
            {"category_id": category_id},
        )

    with pytest.raises(DBAPIError, match=r"descente\) refusée : la table pois contient 1 ligne"):
        command.downgrade(alembic_config, INITIAL_REVISION)

    # Rien n'a changé : révision, adresse et colonnes ajoutées sont intactes.
    assert current_revision(committed_engine) == CATALOGUE_REVISION
    with committed_engine.connect() as connection:
        address = connection.execute(text("SELECT address FROM pois")).scalar_one()
    assert address == {"street": "Derb"}


def test_upgrade_is_refused_when_pois_is_not_empty(
    committed_engine: Engine, alembic_config: Config, restore_head: None
) -> None:
    command.downgrade(alembic_config, INITIAL_REVISION)
    try:
        with committed_engine.begin() as connection:
            category_id = connection.execute(INSERT_CATEGORY).scalar_one()
            connection.execute(
                text(
                    "INSERT INTO pois (osm_type, osm_id, name, category_id, geom, address) "
                    "VALUES ('node', 1, 'Lieu', :category_id, "
                    "ST_GeogFromText('SRID=4326;POINT(-7.98917 31.62583)'), 'Derb')"
                ),
                {"category_id": category_id},
            )

        with pytest.raises(DBAPIError, match=r"montée\) refusée : la table pois contient 1 ligne"):
            command.upgrade(alembic_config, "head")

        assert current_revision(committed_engine) == INITIAL_REVISION
        assert column_types(committed_engine)["address"] == "character varying"
    finally:
        # Ancien schéma : committed_engine ne peut nettoyer qu'après le retour en head.
        with committed_engine.begin() as connection:
            connection.execute(text("DELETE FROM pois"))
            connection.execute(text("DELETE FROM categories"))


# ---------------------------------------------------------------------------
# Synchronisation complète migration / modèles (au-delà de compare_metadata)
# ---------------------------------------------------------------------------

# Schéma temporaire créé puis annulé (ROLLBACK) dans la même transaction.
MODELS_SCHEMA = "models_ddl_check"

# Contraintes : définition complète (CHECK, UNIQUE, PK, FK avec ON DELETE) et caractère différé.
SCHEMA_CONSTRAINTS = text(
    """
    SELECT rel.relname, con.conname, con.contype, pg_get_constraintdef(con.oid),
           con.condeferrable, con.condeferred
    FROM pg_catalog.pg_constraint con
    JOIN pg_catalog.pg_class rel ON rel.oid = con.conrelid
    WHERE rel.relnamespace = CAST(:schema AS regnamespace) AND rel.relname = ANY(:tables)
    """
)
# Colonnes : type avec précision (format_type), NOT NULL et défaut serveur.
SCHEMA_COLUMNS = text(
    """
    SELECT rel.relname, att.attname, pg_catalog.format_type(att.atttypid, att.atttypmod),
           att.attnotnull, pg_catalog.pg_get_expr(def.adbin, def.adrelid)
    FROM pg_catalog.pg_attribute att
    JOIN pg_catalog.pg_class rel ON rel.oid = att.attrelid
    LEFT JOIN pg_catalog.pg_attrdef def ON def.adrelid = att.attrelid AND def.adnum = att.attnum
    WHERE rel.relnamespace = CAST(:schema AS regnamespace) AND rel.relname = ANY(:tables)
      AND att.attnum > 0 AND NOT att.attisdropped
    """
)
# Index : définition complète (méthode, colonnes, classes d'opérateurs, unicité), sans le schéma.
SCHEMA_INDEXES = text(
    """
    SELECT tbl.relname, idx.relname,
           replace(pg_catalog.pg_get_indexdef(idx.oid), ' ON ' || :schema || '.', ' ON ')
    FROM pg_catalog.pg_index i
    JOIN pg_catalog.pg_class idx ON idx.oid = i.indexrelid
    JOIN pg_catalog.pg_class tbl ON tbl.oid = i.indrelid
    WHERE tbl.relnamespace = CAST(:schema AS regnamespace) AND tbl.relname = ANY(:tables)
    """
)


def schema_ddl(connection, schema: str) -> dict[str, dict[tuple[str, str], tuple]]:
    """Définitions réelles (pg_catalog) des tables applicatives d'un schéma."""
    params = {"schema": schema, "tables": sorted(Base.metadata.tables)}
    return {
        kind: {(row[0], row[1]): tuple(row[2:]) for row in connection.execute(query, params)}
        for kind, query in (
            ("constraints", SCHEMA_CONSTRAINTS),
            ("columns", SCHEMA_COLUMNS),
            ("indexes", SCHEMA_INDEXES),
        )
    }


def test_migrated_schema_matches_models_ddl(engine: Engine) -> None:
    """Le schéma migré (head) est identique, définition par définition, à celui des modèles.

    Complète compare_metadata, qui ne compare ni les expressions des CHECK, ni les défauts
    serveur, ni le caractère différé des contraintes. Les modèles sont créés dans un schéma
    temporaire, dans une transaction annulée à la fin : rien ne persiste dans tourisme_test.
    """
    connection = engine.connect()
    transaction = connection.begin()
    try:
        # Relevé du schéma migré AVANT de changer le search_path : les noms y restent courts.
        migrated_schema = connection.execute(text("SELECT current_schema()")).scalar_one()
        migrated = schema_ddl(connection, migrated_schema)

        connection.execute(text(f"CREATE SCHEMA {MODELS_SCHEMA}"))
        # public reste visible pour les types et classes d'opérateurs (PostGIS, pg_trgm).
        connection.execute(text(f"SET LOCAL search_path TO {MODELS_SCHEMA}, public"))
        # checkfirst=False : le dialecte vérifierait l'existence dans son schéma par défaut
        # (public, déjà migré) et ne créerait rien dans le schéma temporaire.
        Base.metadata.create_all(connection, checkfirst=False)
        models = schema_ddl(connection, MODELS_SCHEMA)
    finally:
        transaction.rollback()
        connection.close()

    # Toutes les tables des modèles sont présentes dans le schéma migré.
    assert {table for table, _ in migrated["columns"]} == set(Base.metadata.tables)
    for kind in ("constraints", "columns", "indexes"):
        assert migrated[kind] == models[kind], f"{kind} : migration et modèles divergent"

    # Points sensibles de l'ADR 007 vérifiés explicitement.
    constraints = migrated["constraints"]
    assert constraints[("pois", "ck_pois_data_quality_range")] == (
        "c",
        "CHECK (((data_quality >= (0)::numeric) AND (data_quality <= (1)::numeric)))",
        False,
        False,
    )
    assert constraints[("pois", "uq_pois_rank")] == (
        "u",
        "UNIQUE (rank) DEFERRABLE INITIALLY DEFERRED",
        True,
        True,
    )
    assert constraints[("pois", "uq_pois_place_id")] == ("u", "UNIQUE (place_id)", False, False)
    # Défaut recréé dans le nouveau type (et non resté en '0'::real).
    assert migrated["columns"][("pois", "data_quality")] == (
        "numeric(7,6)",
        True,
        "'0'::numeric",
    )

    # Le contrôle porte sur un schéma temporaire annulé : rien ne subsiste.
    with engine.connect() as check:
        leftover = check.execute(
            text("SELECT count(*) FROM pg_catalog.pg_namespace WHERE nspname = :schema"),
            {"schema": MODELS_SCHEMA},
        ).scalar_one()
    assert leftover == 0
