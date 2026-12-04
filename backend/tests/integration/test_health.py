from collections.abc import Iterator

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app import __version__
from app.core.database import build_engine, get_db
from app.main import app


def test_health_ok_when_database_and_postgis_available(client: TestClient) -> None:
    response = client.get("/health")

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ok"
    assert body["version"] == __version__
    assert body["checks"]["database"]["status"] == "ok"
    assert body["checks"]["database"]["detail"].startswith("PostGIS")


def test_health_returns_503_when_database_unreachable() -> None:
    # Port 1 : aucune base n'écoute -> connexion refusée immédiatement.
    unreachable = build_engine("postgresql+psycopg://user:pwd@127.0.0.1:1/none")

    def override_get_db() -> Iterator[Session]:
        session = Session(bind=unreachable)
        try:
            yield session
        finally:
            session.close()

    app.dependency_overrides[get_db] = override_get_db
    try:
        with TestClient(app) as test_client:
            response = test_client.get("/health")
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 503
    body = response.json()
    assert body["status"] == "degraded"
    assert body["checks"]["database"] == {"status": "error", "detail": "database unreachable"}


def test_openapi_documentation_is_served(client: TestClient) -> None:
    response = client.get("/openapi.json")

    assert response.status_code == 200
    assert "/health" in response.json()["paths"]
