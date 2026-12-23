"""POST /api/v1/itineraries sur tourisme_test, avec OSRM simulé (respx) ou Haversine."""

from collections.abc import Iterator
from datetime import UTC, datetime
from decimal import Decimal

import httpx
import pytest
import respx
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.api.v1.itineraries import routing_provider
from app.main import app
from app.models import Category, Poi
from app.models.enums import CoordPrecision, HoursStatus, OsmType, SelectionPhase, ValueOrigin
from app.routing.providers import HaversineProvider, OsrmProvider

OSRM = "https://osrm.test/routed-foot"

# Points alignés d'ouest en est : l'ordre optimal depuis A est A, B, C, D.
POSITIONS = {
    "A": (31.6250, -7.9950),
    "B": (31.6250, -7.9900),
    "C": (31.6250, -7.9850),
    "D": (31.6250, -7.9800),
}


@pytest.fixture
def places(db_session: Session) -> dict[str, Poi]:
    category = Category(
        code="monument", name_fr="Monuments", name_en="Monuments", default_duration_min=60
    )
    db_session.add(category)
    db_session.flush()
    pois = {}
    for index, (label, (lat, lon)) in enumerate(POSITIONS.items(), start=1):
        pois[label] = Poi(
            osm_type=OsmType.NODE,
            osm_id=index,
            place_id=f"osm:node/{index}",
            name=f"Lieu {label}",
            category=category,
            geom=f"SRID=4326;POINT({lon} {lat})",
            coord_precision=CoordPrecision.EXACT,
            enriched={},
            rank=index,
            rank_in_category=index,
            phase=SelectionPhase.TARGET,
            estimated_cost_mad=Decimal("20"),
            cost_origin=ValueOrigin.ESTIMATED,
            visit_duration_min=30 if label != "D" else None,
            duration_origin=ValueOrigin.ESTIMATED if label != "D" else None,
            hours_status=HoursStatus.OSM_PARSED,
        )
    db_session.add_all(pois.values())
    db_session.flush()
    return pois


@pytest.fixture
def haversine() -> Iterator[None]:
    app.dependency_overrides[routing_provider] = HaversineProvider
    yield
    app.dependency_overrides.pop(routing_provider, None)


@pytest.fixture
def osrm() -> Iterator[None]:
    app.dependency_overrides[routing_provider] = lambda: OsrmProvider(OSRM)
    yield
    app.dependency_overrides.pop(routing_provider, None)


def _ids(places, *labels) -> list[int]:
    return [places[label].id for label in labels]


def _names(body) -> list[str]:
    return [stop["place"]["name"] for stop in body["stops"]]


def test_order_is_optimized_from_first_place(client: TestClient, places, haversine) -> None:
    body = client.post(
        "/api/v1/itineraries", json={"poi_ids": _ids(places, "A", "D", "B", "C")}
    ).json()
    assert body["routing_provider"] == "haversine"
    assert _names(body) == ["Lieu A", "Lieu B", "Lieu C", "Lieu D"]
    first, second = body["stops"][0], body["stops"][1]
    assert first["leg_distance_m"] == 0
    assert 550 < second["leg_distance_m"] < 700  # ~474 m × 1,3
    assert body["total_distance_m"] == pytest.approx(
        sum(s["leg_distance_m"] for s in body["stops"]), abs=0.5
    )
    assert body["total_visit_min"] == 30 * 3 + 60  # durée inconnue de D : 60 min
    assert body["total_cost_mad"] == 80
    assert body["algorithm"]["method"] == "nearest_neighbor+2opt"
    assert "Durée de visite inconnue comptée 60 min" in body["warnings"]
    assert body["geometry"][0] == pytest.approx(list(POSITIONS["A"]))


def test_paid_place_without_price_is_not_counted(
    client: TestClient, db_session: Session, places, haversine
) -> None:
    places["B"].tags = {"fee": "yes"}  # payant ; 20 MAD n'est que le défaut de la catégorie
    db_session.flush()
    body = client.post("/api/v1/itineraries", json={"poi_ids": _ids(places, "A", "B")}).json()
    assert [s["place"]["cost_status"] for s in body["stops"]] == ["estimated", "paid_unknown"]
    assert body["total_cost_mad"] == 20
    assert "1 lieu payant sans tarif connu : non compté dans le coût total" in body["warnings"]


def test_explicit_start_and_return(client: TestClient, places, haversine) -> None:
    payload = {
        "poi_ids": _ids(places, "B", "C"),
        "start_latitude": POSITIONS["D"][0],
        "start_longitude": POSITIONS["D"][1],
        "return_to_start": True,
        "start_time": "2026-12-24T09:00:00+00:00",
    }
    body = client.post("/api/v1/itineraries", json=payload).json()
    assert body["start"] == pytest.approx(list(POSITIONS["D"]))
    assert _names(body) == ["Lieu C", "Lieu B"]
    assert body["return_leg_distance_m"] > 0
    assert len(body["geometry"]) == 4  # départ, C, B, retour
    arrival = datetime.fromisoformat(body["stops"][0]["arrival_time"])
    assert arrival > datetime(2026, 12, 24, 9, tzinfo=UTC)
    assert body["stops"][0]["departure_time"] is not None
    assert body["total_duration_min"] >= body["total_visit_min"]


def test_single_place(client: TestClient, places, haversine) -> None:
    body = client.post("/api/v1/itineraries", json={"poi_ids": _ids(places, "C")}).json()
    assert _names(body) == ["Lieu C"]
    assert body["total_distance_m"] == 0


@respx.mock
def test_osrm_is_used_when_available(client: TestClient, places, osrm) -> None:
    x = [2, 0, 1]  # positions de C, A, B (ordre de la requête)
    durations = [[abs(x[i] - x[j]) * 400.0 for j in range(3)] for i in range(3)]
    respx.get(url__startswith=f"{OSRM}/table/").respond(
        json={
            "code": "Ok",
            "durations": durations,
            "distances": [[v * 1.25 for v in row] for row in durations],
        }
    )
    respx.get(url__startswith=f"{OSRM}/route/").respond(
        json={
            "code": "Ok",
            "routes": [
                {
                    "geometry": {
                        "coordinates": [[-7.995, 31.625], [-7.99, 31.6252], [-7.985, 31.625]]
                    },
                    "legs": [
                        {"distance": 510.0, "duration": 410.0},
                        {"distance": 505.0, "duration": 405.0},
                    ],
                }
            ],
        }
    )
    body = client.post("/api/v1/itineraries", json={"poi_ids": _ids(places, "C", "A", "B")}).json()
    assert body["routing_provider"] == "osrm"
    assert _names(body) == ["Lieu C", "Lieu B", "Lieu A"]
    assert body["total_distance_m"] == 1015.0
    assert body["total_travel_s"] == 815.0
    assert len(body["geometry"]) == 3
    assert body["warnings"] == []


@respx.mock
def test_osrm_failure_falls_back_to_haversine(client: TestClient, places, osrm) -> None:
    respx.get(url__startswith=OSRM).mock(side_effect=httpx.ConnectError("injoignable"))
    body = client.post("/api/v1/itineraries", json={"poi_ids": _ids(places, "A", "B")}).json()
    assert body["routing_provider"] == "haversine"
    assert body["algorithm"]["matrix_provider"] == "haversine"
    assert "Service OSRM indisponible : distances estimées à vol d'oiseau × 1,3" in body["warnings"]


@respx.mock
def test_route_failure_keeps_osrm_matrix(client: TestClient, places, osrm) -> None:
    respx.get(url__startswith=f"{OSRM}/table/").respond(
        json={
            "code": "Ok",
            "durations": [[0, 300.0], [300.0, 0]],
            "distances": [[0, 450.0], [450.0, 0]],
        }
    )
    respx.get(url__startswith=f"{OSRM}/route/").respond(status_code=502)
    body = client.post("/api/v1/itineraries", json={"poi_ids": _ids(places, "A", "B")}).json()
    assert body["routing_provider"] == "haversine"
    assert body["algorithm"]["matrix_provider"] == "osrm"
    assert body["stops"][1]["leg_distance_m"] == 450.0  # tronçon issu de la matrice OSRM
    assert "Tracé OSRM indisponible : segments droits entre les étapes" in body["warnings"]


def test_unknown_place_is_404(client: TestClient, places, haversine) -> None:
    response = client.post("/api/v1/itineraries", json={"poi_ids": [999999]})
    assert response.status_code == 404


@pytest.mark.parametrize(
    "payload",
    [
        {"poi_ids": []},
        {"poi_ids": list(range(1, 14))},
        {"poi_ids": [1, 1]},
        {"poi_ids": [1], "start_latitude": 31.6},
    ],
)
def test_invalid_requests_are_rejected(client: TestClient, places, haversine, payload) -> None:
    assert client.post("/api/v1/itineraries", json=payload).status_code == 422
