from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.config import Config
from alembic.runtime.migration import MigrationContext
from sqlalchemy import inspect, text
from sqlalchemy.engine import Engine

from app.core.alembic_utils import include_object
from app.models import Base

APP_TABLES = {"categories", "pois", "itineraries", "itinerary_stops"}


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
