"""Embeddings en base et POST /api/v1/recommendations, sur tourisme_test.

Un encodeur factice déterministe (sac de mots haché sur 384 dimensions) remplace le modèle : la
similarité cosinus, le stockage et le classement sont testés sans téléchargement. Un test séparé
utilise le vrai modèle s'il est présent dans le cache local.
"""

import zlib
from collections.abc import Iterator
from decimal import Decimal

import numpy as np
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.api.v1.recommendations import encoder_dependency
from app.main import app
from app.models import Category, Poi
from app.models.enums import CoordPrecision, HoursStatus, OsmType, SelectionPhase, ValueOrigin
from app.recommendation.embeddings import embed_active_pois, load_matrix
from app.recommendation.encoder import EMBEDDING_DIM, model_cache_dir
from app.recommendation.text import normalize_words


class FakeEncoder:
    name = "fake-bag-of-words"

    def encode(self, texts: list[str]) -> np.ndarray:
        vectors = np.zeros((len(texts), EMBEDDING_DIM), dtype=np.float32)
        for row, value in enumerate(texts):
            for word in normalize_words(value):
                vectors[row, zlib.crc32(word.encode()) % EMBEDDING_DIM] += 1.0
            if not vectors[row].any():
                vectors[row, 0] = 1.0
        return vectors / np.linalg.norm(vectors, axis=1, keepdims=True)


def _poi(category: Category, osm_id: int, name: str, **extra) -> Poi:
    values = {
        "osm_type": OsmType.NODE,
        "osm_id": osm_id,
        "place_id": f"osm:node/{osm_id}",
        "name": name,
        "category": category,
        "geom": "SRID=4326;POINT(-7.98917 31.62583)",
        "coord_precision": CoordPrecision.EXACT,
        "enriched": {},
        "rank": osm_id,
        "rank_in_category": osm_id,
        "phase": SelectionPhase.TARGET,
        "estimated_cost_mad": Decimal("50"),
        "cost_origin": ValueOrigin.ESTIMATED,
        "visit_duration_min": 60,
        "duration_origin": ValueOrigin.ESTIMATED,
    }
    values.update(extra)
    return Poi(**values)


@pytest.fixture
def places(db_session: Session) -> dict[str, Poi]:
    museum = Category(code="museum", name_fr="Musées", name_en="Museums", default_duration_min=60)
    food = Category(
        code="restaurant", name_fr="Restaurants", name_en="Restaurants", default_duration_min=75
    )
    garden = Category(
        code="garden_park", name_fr="Jardins", name_en="Gardens", default_duration_min=45
    )
    db_session.add_all([museum, food, garden])
    db_session.flush()
    pois = {
        "art": _poi(
            museum,
            1,
            "Musée d'art islamique",
            tags={"tourism": "museum", "museum": "art"},
            description_text="Céramiques et calligraphie",
            osm_notoriety_proxy=Decimal("0.2"),
        ),
        "tajine": _poi(
            food,
            2,
            "Chez Tajine",
            tags={"amenity": "restaurant", "cuisine": "moroccan"},
            estimated_cost_mad=Decimal("150"),
            visit_duration_min=75,
            osm_notoriety_proxy=Decimal("0.9"),
        ),
        "garden": _poi(
            garden,
            3,
            "Jardin secret",
            tags={"leisure": "garden"},
            estimated_cost_mad=None,
            cost_origin=None,
            visit_duration_min=None,
            duration_origin=None,
            osm_notoriety_proxy=None,
        ),
    }
    db_session.add_all(pois.values())
    db_session.flush()
    return pois


@pytest.fixture
def fake_encoder() -> Iterator[FakeEncoder]:
    encoder = FakeEncoder()
    app.dependency_overrides[encoder_dependency] = lambda: encoder
    yield encoder
    app.dependency_overrides.pop(encoder_dependency, None)


@pytest.fixture
def no_encoder() -> Iterator[None]:
    app.dependency_overrides[encoder_dependency] = lambda: None
    yield
    app.dependency_overrides.pop(encoder_dependency, None)


def _embed(db_session: Session) -> None:
    embed_active_pois(db_session.connection(), FakeEncoder())


def _post(client: TestClient, **body) -> dict:
    response = client.post("/api/v1/recommendations", json=body)
    assert response.status_code == 200, response.text
    return response.json()


def _names(body: dict) -> list[str]:
    return [item["place"]["name"] for item in body["items"]]


def test_embeddings_are_stored_with_384_finite_dimensions(db_session: Session, places) -> None:
    connection = db_session.connection()
    before = connection.execute(text("SELECT id, updated_at FROM pois ORDER BY id")).all()

    result = embed_active_pois(connection, FakeEncoder())

    assert (result.total, result.updated, result.unchanged) == (3, 3, 0)
    rows = connection.execute(text("SELECT embedding FROM pois ORDER BY id")).all()
    for (vector,) in rows:
        assert len(vector) == EMBEDDING_DIM
        assert np.isfinite(vector).all()
        assert np.linalg.norm(vector) == pytest.approx(1.0, abs=1e-5)
    after = connection.execute(text("SELECT id, updated_at FROM pois ORDER BY id")).all()
    assert after == before  # seule la colonne embedding est écrite


def test_embedding_generation_is_idempotent(db_session: Session, places) -> None:
    _embed(db_session)
    again = embed_active_pois(db_session.connection(), FakeEncoder())
    assert (again.updated, again.unchanged) == (0, 3)


def test_inactive_places_are_not_embedded(db_session: Session, places) -> None:
    places["garden"].is_active = False
    places["garden"].rank = places["garden"].rank_in_category = places["garden"].phase = None
    db_session.flush()
    assert embed_active_pois(db_session.connection(), FakeEncoder()).total == 2
    ids, matrix = load_matrix(db_session.connection())
    assert ids == [places["art"].id, places["tajine"].id]
    assert matrix.shape == (2, EMBEDDING_DIM)


def test_semantic_ranking_follows_interests(
    client: TestClient, db_session: Session, places, fake_encoder
) -> None:
    _embed(db_session)
    body = _post(client, interests="musée art calligraphie")
    assert body["method"] == "semantic"
    assert body["model"] == "fake-bag-of-words"
    assert _names(body)[0] == "Musée d'art islamique"
    first = body["items"][0]
    assert 0 < first["semantic_similarity"] <= 1
    assert first["reasons"][0].startswith("Proche de vos centres d'intérêt")

    body = _post(client, interests="restaurant cuisine marocaine tajine")
    assert _names(body)[0] == "Chez Tajine"


def test_without_interests_uses_popularity(client: TestClient, places, fake_encoder) -> None:
    body = _post(client)
    assert body["method"] == "popularity"
    assert _names(body)[0] == "Chez Tajine"  # notoriété 0,9
    assert all(item["semantic_similarity"] is None for item in body["items"])


def test_fallback_without_model(client: TestClient, db_session: Session, places, no_encoder):
    _embed(db_session)
    body = _post(client, interests="jardins")
    assert body["method"] == "keyword"
    assert body["model"] is None
    assert _names(body)[0] == "Jardin secret"
    assert body["warnings"] == [
        "Modèle d'IA ou embeddings indisponibles : pertinence calculée par mots-clés"
    ]


def test_fallback_when_embeddings_are_missing(client: TestClient, places, fake_encoder) -> None:
    body = _post(client, interests="tajine")
    assert body["method"] == "keyword"
    assert _names(body)[0] == "Chez Tajine"


def test_budget_and_time_constraints(client: TestClient, places, fake_encoder) -> None:
    body = _post(client, budget_mad=100, available_minutes=80)
    assert "Chez Tajine" not in _names(body)  # 150 MAD > 100 MAD
    plan = body["plan"]
    assert plan["visit_time_min"] == 60  # 80 min × 0,75
    assert plan["total_visit_min"] <= 60
    assert plan["total_cost_mad"] <= 100
    assert len(plan["place_ids"]) == 1


def test_only_preferred_categories(client: TestClient, places, fake_encoder) -> None:
    body = _post(client, categories=["garden_park"], only_preferred_categories=True)
    assert _names(body) == ["Jardin secret"]
    assert "Catégorie préférée : Jardins" in body["items"][0]["reasons"]
    assert "Tarif non renseigné" in body["items"][0]["reasons"]


def test_known_hours_only_and_reasons(
    client: TestClient, db_session: Session, places, fake_encoder
) -> None:
    weekly = {"mo": [{"start": "09:00", "end": "17:00", "state": "open"}]}
    known = "Horaires d'ouverture connus (OpenStreetMap)"
    # art : horaires saisonniers OSM ; tajine : horaires supposés ; garden : aucun horaire.
    for name, status, raw, assumed in (
        ("art", HoursStatus.OSM_PARSED, "Oct-Apr: 08:00-17:30", None),
        ("tajine", HoursStatus.UNKNOWN, None, {"raw": "Mo 09:00-17:00", "weekly": weekly}),
        ("garden", HoursStatus.UNKNOWN, None, None),
    ):
        places[name].hours_status = status
        places[name].opening_hours_raw = raw
        places[name].opening_hours = {}  # force l'écriture du null JSON, comme l'ETL
        db_session.flush()
        places[name].opening_hours = None
        places[name].assumed_opening_hours = assumed
    db_session.flush()

    everything = _post(client)["items"]
    assert len(everything) == 3
    announced = {i["place"]["name"] for i in everything if known in i["reasons"]}
    assert announced == {"Musée d'art islamique"}  # jamais pour des horaires supposés ou absents

    filtered = _post(client, known_hours_only=True)
    assert [i["place"]["name"] for i in filtered["items"]] == ["Musée d'art islamique"]
    assert filtered["plan"]["place_ids"] == [places["art"].id]


def test_paid_place_without_price_is_never_free(
    client: TestClient, db_session: Session, places, fake_encoder
) -> None:
    art = places["art"]
    art.tags = {**art.tags, "fee": "yes"}  # payant ; 50 MAD n'est que le défaut de la catégorie
    db_session.flush()

    body = _post(client, budget_mad=200)
    item = next(i for i in body["items"] if i["place"]["id"] == art.id)
    assert item["in_plan"]
    assert item["place"]["cost_status"] == "paid_unknown"
    assert item["place"]["cost_mad"] is None
    assert "Payant : tarif non renseigné" in item["reasons"]
    assert body["plan"]["total_cost_mad"] == 150  # tajine seul : aucun prix inventé
    assert "1 lieu payant sans tarif connu : non compté dans le coût total" in body["warnings"]

    free_only = _post(client, budget_mad=0)
    assert art.id not in [i["place"]["id"] for i in free_only["items"]]


def test_impossible_constraints_give_warning(client: TestClient, places, fake_encoder) -> None:
    body = _post(client, categories=["restaurant"], only_preferred_categories=True, budget_mad=10)
    assert body["items"] == []
    assert body["warnings"] == ["Aucun lieu ne respecte ces contraintes de budget et de temps"]


def test_distance_is_reported_with_position(client: TestClient, places, fake_encoder) -> None:
    body = _post(client, latitude=31.62583, longitude=-7.98917, limit=1)
    assert len(body["items"]) == 1
    assert body["items"][0]["place"]["distance_m"] == pytest.approx(0, abs=1)


@pytest.mark.parametrize(
    "body",
    [
        {"latitude": 31.6},
        {"budget_mad": -1},
        {"limit": 0},
        {"pace": "fast"},
        {"interests": "x" * 301},
    ],
)
def test_invalid_requests_are_rejected(client: TestClient, places, fake_encoder, body) -> None:
    assert client.post("/api/v1/recommendations", json=body).status_code == 422


@pytest.mark.skipif(
    not (
        model_cache_dir() / "models--sentence-transformers--paraphrase-multilingual-MiniLM-L12-v2"
    ).exists(),
    reason="modèle absent du cache local (python -m app.recommendation.embed le télécharge)",
)
def test_real_model_gives_384_dimensions_and_multilingual_similarity() -> None:
    from app.recommendation.encoder import load_encoder

    encoder = load_encoder(allow_download=False)
    vectors = encoder.encode(["musée d'art marocain", "museum of moroccan art", "tajine"])
    assert vectors.shape == (3, EMBEDDING_DIM)
    similarity = vectors @ vectors.T
    assert similarity[0, 1] > 0.8 > similarity[0, 2]
