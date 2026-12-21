"""Endpoints du catalogue (/api/v1/categories, /api/v1/pois) sur tourisme_test.

Chaque test passe par la fixture client (transaction annulée à la fin) : aucune ligne ne reste.
"""

from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.models import Category, Poi
from app.models.enums import CoordPrecision, HoursStatus, OsmType, SelectionPhase, ValueOrigin

JEMAA = (31.62583, -7.98917)
KOUTOUBIA = (31.62361, -7.99361)
MAJORELLE = (31.64137, -8.00292)

WEEKLY = {day: [{"start": "09:00", "end": "17:00", "state": "open"}] for day in ("mo", "tu")}


def _category(db: Session, code: str, name_fr: str) -> Category:
    category = Category(
        code=code, name_fr=name_fr, name_en=code, icon="museum", default_duration_min=60
    )
    db.add(category)
    db.flush()
    return category


def _poi(category: Category, osm_id: int, name: str, at: tuple[float, float], **extra) -> Poi:
    values = {
        "osm_type": OsmType.NODE,
        "osm_id": osm_id,
        "place_id": f"osm:node/{osm_id}",
        "name": name,
        "category": category,
        "geom": f"SRID=4326;POINT({at[1]} {at[0]})",
        "coord_precision": CoordPrecision.EXACT,
        "enriched": {
            "values": {"cost_mad": {"basis": "défaut de la catégorie (estimation)"}},
        },
        "rank": osm_id,
        "rank_in_category": 1,
        "phase": SelectionPhase.TARGET,
    }
    values.update(extra)
    return Poi(**values)


@pytest.fixture
def catalogue(db_session: Session) -> dict[str, Poi]:
    museum = _category(db_session, "museum", "Musées")
    garden = _category(db_session, "garden_park", "Jardins")
    pois = {
        "jemaa": _poi(
            museum,
            1,
            "Musée Jemaa",
            JEMAA,
            estimated_cost_mad=Decimal("50"),
            cost_origin=ValueOrigin.ESTIMATED,
            visit_duration_min=60,
            duration_origin=ValueOrigin.ESTIMATED,
            opening_hours=WEEKLY,
            opening_hours_raw="Mo-Tu 09:00-17:00",
            hours_status=HoursStatus.OSM_PARSED,
            address={"street": "Derb Test"},
            tags={"website": "https://example.org", "cuisine": "moroccan"},
            description_text="Petit musée",
        ),
        "koutoubia": _poi(
            museum,
            2,
            "Musée Koutoubia",
            KOUTOUBIA,
            estimated_cost_mad=Decimal("120"),
            cost_origin=ValueOrigin.ESTIMATED,
        ),
        "majorelle": _poi(
            garden,
            3,
            "Jardin Majorelle",
            MAJORELLE,
            assumed_opening_hours={"raw": "Mo-Su 08:00-18:00", "weekly": WEEKLY, "is_24_7": False},
        ),
        "inactive": _poi(
            garden,
            4,
            "Jardin fermé",
            JEMAA,
            is_active=False,
            rank=None,
            phase=None,
            rank_in_category=None,
        ),
    }
    db_session.add_all(pois.values())
    db_session.flush()
    return pois


def test_categories_count_only_active_places(client: TestClient, catalogue) -> None:
    body = client.get("/api/v1/categories").json()
    counts = {c["code"]: c["place_count"] for c in body}
    assert counts == {"museum": 2, "garden_park": 1}


def test_pois_are_listed_by_rank_without_inactive(client: TestClient, catalogue) -> None:
    body = client.get("/api/v1/pois").json()
    assert body["total"] == 3
    assert [p["name"] for p in body["items"]] == [
        "Musée Jemaa",
        "Musée Koutoubia",
        "Jardin Majorelle",
    ]
    first = body["items"][0]
    assert first["latitude"] == pytest.approx(JEMAA[0])
    assert first["longitude"] == pytest.approx(JEMAA[1])
    assert first["cost_mad"] == {
        "value": 50.0,
        "origin": "estimated",
        "basis": "défaut de la catégorie (estimation)",
    }
    assert first["distance_m"] is None


def test_filters_by_category_query_and_cost(client: TestClient, catalogue) -> None:
    def names(**params) -> list[str]:
        return [p["name"] for p in client.get("/api/v1/pois", params=params).json()["items"]]

    assert names(category="garden_park") == ["Jardin Majorelle"]
    assert names(q="koutou") == ["Musée Koutoubia"]
    assert names(q="jardins") == ["Jardin Majorelle"]  # nom de la catégorie
    assert names(q="moroc") == ["Musée Jemaa"]  # cuisine
    assert names(max_cost=100) == ["Musée Jemaa", "Jardin Majorelle"]  # coût inconnu conservé
    assert names(known_hours_only=True) == ["Musée Jemaa"]


def test_distance_sort_and_radius(client: TestClient, catalogue) -> None:
    params = {"lat": JEMAA[0], "lon": JEMAA[1], "sort": "distance"}
    items = client.get("/api/v1/pois", params=params).json()["items"]
    assert [p["name"] for p in items] == ["Musée Jemaa", "Musée Koutoubia", "Jardin Majorelle"]
    assert items[0]["distance_m"] == pytest.approx(0, abs=1)
    assert 400 < items[1]["distance_m"] < 600

    near = client.get("/api/v1/pois", params={**params, "radius_m": 1000}).json()
    assert near["total"] == 2


def test_pagination(client: TestClient, catalogue) -> None:
    body = client.get("/api/v1/pois", params={"limit": 1, "offset": 1}).json()
    assert body["total"] == 3
    assert [p["name"] for p in body["items"]] == ["Musée Koutoubia"]


@pytest.mark.parametrize(
    "params",
    [{"lat": 31.6}, {"radius_m": 100}, {"sort": "distance"}, {"limit": 0}, {"limit": 500}],
)
def test_invalid_parameters_are_rejected(client: TestClient, catalogue, params) -> None:
    assert client.get("/api/v1/pois", params=params).status_code == 422


def test_poi_detail_with_osm_hours(client: TestClient, catalogue) -> None:
    body = client.get(f"/api/v1/pois/{catalogue['jemaa'].id}").json()
    assert body["description"] == "Petit musée"
    assert body["address"] == {"street": "Derb Test"}
    assert body["website"] == "https://example.org"
    assert body["opening_hours"]["origin"] == "osm"
    assert body["opening_hours"]["raw"] == "Mo-Tu 09:00-17:00"
    assert body["opening_hours"]["weekly"] == WEEKLY


def test_poi_detail_with_assumed_hours(client: TestClient, catalogue) -> None:
    body = client.get(f"/api/v1/pois/{catalogue['majorelle'].id}").json()
    assert body["opening_hours"]["origin"] == "assumed"
    assert body["cost_mad"] is None


def test_unknown_or_inactive_poi_is_404(client: TestClient, catalogue) -> None:
    assert client.get("/api/v1/pois/999999").status_code == 404
    assert client.get(f"/api/v1/pois/{catalogue['inactive'].id}").status_code == 404
