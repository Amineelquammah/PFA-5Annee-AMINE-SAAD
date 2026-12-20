"""Fixtures communes.

Stratégie : la base de test est migrée une fois par session (alembic upgrade head),
puis chaque test s'exécute dans une transaction annulée à la fin -> tests isolés et rapides.

Seule tourisme_test est utilisée (TEST_DATABASE_URL) ; la base tourisme n'est jamais migrée par
les tests (ADR 007, section 8). Le downgrade base final exige une table pois vide (garde-fou de la
migration n° 2) : les tests qui valident réellement des transactions utilisent committed_engine,
qui nettoie leurs lignes même en cas d'échec.
"""

from collections.abc import Iterator
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import inspect, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.database import build_engine, get_db
from app.main import app

BACKEND_DIR = Path(__file__).resolve().parents[1]

# Tables vidées après un test qui valide des transactions, dans l'ordre des clés étrangères.
COMMITTED_TABLES = ("itinerary_stops", "itineraries", "pois", "catalogue_loads", "categories")


def make_alembic_config(url: str) -> Config:
    cfg = Config(str(BACKEND_DIR / "alembic.ini"))
    cfg.set_main_option("script_location", str(BACKEND_DIR / "alembic"))
    cfg.set_main_option("sqlalchemy.url", url.replace("%", "%%"))
    cfg.attributes["configure_logger"] = False
    return cfg


@pytest.fixture(scope="session")
def test_db_url() -> str:
    settings = get_settings()
    # Garde-fou : la session de tests finit par "alembic downgrade base" (suppression des tables).
    if settings.test_database_url == settings.database_url:
        pytest.exit("TEST_DATABASE_URL doit être différente de DATABASE_URL", returncode=2)
    return settings.test_database_url


@pytest.fixture(scope="session")
def alembic_config(test_db_url: str) -> Config:
    return make_alembic_config(test_db_url)


def count_pois(eng: Engine) -> int:
    """Nombre de lignes de pois (0 si la table n'existe pas)."""
    if not inspect(eng).has_table("pois"):
        return 0
    with eng.connect() as connection:
        return connection.execute(text("SELECT count(*) FROM pois")).scalar_one()


@pytest.fixture(scope="session")
def engine(test_db_url: str, alembic_config: Config) -> Iterator[Engine]:
    command.upgrade(alembic_config, "head")
    eng = build_engine(test_db_url)
    yield eng
    remaining = count_pois(eng)
    eng.dispose()
    # Aucun vidage automatique : un test qui a oublié son nettoyage doit être signalé.
    if remaining:
        pytest.fail(
            f"pois contient encore {remaining} ligne(s) en fin de session : downgrade base non "
            "exécuté (garde-fou de la migration n° 2). Un test qui valide des transactions doit "
            "utiliser la fixture committed_engine.",
            pytrace=False,
        )
    command.downgrade(alembic_config, "base")


@pytest.fixture
def committed_engine(engine: Engine) -> Iterator[Engine]:
    """Moteur pour les tests qui valident réellement des transactions (COMMIT, connexions séparées).

    Après le test, réussi ou non, les lignes de COMMITTED_TABLES sont supprimées. Aucune exception
    du test n'est interceptée ; une erreur de nettoyage apparaît comme erreur de la fixture.
    """
    yield engine
    with engine.begin() as connection:
        for table in COMMITTED_TABLES:
            connection.execute(text(f"DELETE FROM {table}"))


@pytest.fixture
def db_session(engine: Engine) -> Iterator[Session]:
    connection = engine.connect()
    transaction = connection.begin()
    # Les commit/rollback du code testé deviennent des SAVEPOINT : la transaction externe
    # est annulée à la fin du test, la base reste propre.
    session = Session(bind=connection, join_transaction_mode="create_savepoint")
    try:
        yield session
    finally:
        session.close()
        transaction.rollback()
        connection.close()


@pytest.fixture
def client(db_session: Session) -> Iterator[TestClient]:
    def override_get_db() -> Iterator[Session]:
        yield db_session

    app.dependency_overrides[get_db] = override_get_db
    try:
        with TestClient(app) as test_client:
            yield test_client
    finally:
        app.dependency_overrides.clear()
