"""Moteur SQLAlchemy et fourniture des sessions aux endpoints.

Choix : SQLAlchemy synchrone. FastAPI exécute les endpoints synchrones dans un pool de threads,
ce qui suffit largement au volume visé ; on évite la complexité de l'asynchrone (voir ADR 004).
"""

from collections.abc import Iterator

from sqlalchemy import create_engine
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import get_settings


def build_engine(url: str) -> Engine:
    # pool_pre_ping : détecte les connexions mortes (ex. redémarrage de la base).
    return create_engine(url, pool_pre_ping=True, connect_args={"connect_timeout": 3})


engine = build_engine(get_settings().database_url)
SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)


def get_db() -> Iterator[Session]:
    """Dépendance FastAPI : une session par requête, toujours fermée."""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
