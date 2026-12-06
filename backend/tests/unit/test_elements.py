from __future__ import annotations

import json

import pytest

from etl.extract.elements import collect_elements, parse_element
from tests.unit.extract_helpers import fixture_bytes


def load(name: str) -> dict:
    return json.loads(fixture_bytes(name))


def test_node_uses_its_own_coordinates() -> None:
    element = parse_element(load("museum_ok.json")["elements"][0])

    assert element is not None
    assert (element.osm_type, element.osm_id) == ("node", 1000000001)
    assert (element.lat, element.lon) == (31.6316, -7.9851)
    assert element.tags["name:ar"] == "متحف مراكش"


@pytest.mark.parametrize("index", [1, 2], ids=["way", "relation"])
def test_way_and_relation_use_their_center(index: int) -> None:
    raw = load("museum_ok.json")["elements"][index]
    element = parse_element(raw)

    assert element is not None
    assert (element.lat, element.lon) == (raw["center"]["lat"], raw["center"]["lon"])


@pytest.mark.parametrize(
    "raw",
    [
        pytest.param({"type": "way", "id": 1, "tags": {}}, id="voie-sans-centre"),
        pytest.param({"type": "node", "id": 1, "lat": 31.6}, id="nœud-sans-longitude"),
        pytest.param({"type": "area", "id": 1, "lat": 31.6, "lon": -8.0}, id="type-inconnu"),
        pytest.param({"type": "node", "lat": 31.6, "lon": -8.0}, id="sans-identifiant"),
    ],
)
def test_unusable_elements_are_rejected(raw: dict) -> None:
    assert parse_element(raw) is None


def test_tags_are_immutable_and_element_without_tags_is_accepted() -> None:
    element = parse_element({"type": "node", "id": 9, "lat": 31.6, "lon": -8.0})

    assert element is not None
    assert dict(element.tags) == {}
    with pytest.raises(TypeError):
        element.tags["name"] = "x"  # type: ignore[index]


def test_collect_merges_only_on_osm_identifier_and_counts_rejections() -> None:
    summary = collect_elements(
        [("museum", load("museum_ok.json")), ("monument", load("monument_ok.json"))]
    )

    assert summary.total_raw == 6
    assert summary.without_coordinates == 1  # la galerie sans centre
    assert len(summary.elements) == 4  # Dar Si Said (way 2000000002) présent dans les deux lots
    assert summary.in_several_batches == 1
    dar_si_said = next(e for e in summary.elements if e.osm_id == 2000000002)
    assert dar_si_said.matched_batches == ("museum", "monument")


def test_same_name_and_place_but_different_osm_objects_are_not_merged() -> None:
    """La fusion par nom/proximité relève de l'étape E3 : ici, deux objets restent deux objets."""
    twin = {"type": "node", "lat": 31.63, "lon": -7.99, "tags": {"name": "Café de France"}}
    elements = [{"id": 1, **twin}, {"id": 2, **twin}]

    summary = collect_elements([("cafe", {"elements": elements})])

    assert len(summary.elements) == 2
