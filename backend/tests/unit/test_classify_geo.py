"""Classification par les règles d'E1 et outils géographiques."""

from __future__ import annotations

import math
import random

import pytest

from etl.transform.classify import classify
from etl.transform.geo import coordinate_problem, haversine_m, inside_bbox, pairs_within
from tests.unit.transform_helpers import BBOX, default_config

# --- classification ------------------------------------------------------------


@pytest.mark.parametrize(
    ("tags", "category", "others"),
    [
        pytest.param({"tourism": "museum"}, "museum", (), id="musée"),
        pytest.param(
            {"leisure": "garden", "historic": "palace"},
            "monument",
            ("garden_park",),
            id="dar-el-bacha-monument-avant-jardin",
        ),
        pytest.param(
            {"tourism": "gallery", "amenity": "restaurant"},
            "museum",
            ("restaurant",),
            id="dar-cherifa-musée-avant-restaurant",
        ),
        pytest.param(
            {"amenity": "place_of_worship", "historic": "yes", "tourism": "attraction"},
            "religious_site",
            ("monument",),
            id="mosquée-site-religieux-avant-monument",
        ),
        pytest.param(
            {"amenity": "place_of_worship", "historic": "n'importe quoi"},
            "religious_site",
            (),
            id="joker-valeur-quelconque",
        ),
    ],
)
def test_classification_uses_e1_rules_and_priorities(
    tags: dict, category: str, others: tuple[str, ...]
) -> None:
    result = classify(tags, default_config().categories)

    assert result.category == category
    assert result.others == others


def test_unmatched_tags_have_no_category() -> None:
    assert classify({"shop": "supermarket"}, default_config().categories).category is None
    assert classify({"amenity": "place_of_worship"}, default_config().categories).category is None


# --- distances et coordonnées ----------------------------------------------------


def test_haversine_reference_distances() -> None:
    assert haversine_m(0, 0, 1, 0) == pytest.approx(111_195.08, abs=0.5)  # 1° de méridien
    assert haversine_m(31.63, -7.99, 31.63, -7.99) == 0
    assert haversine_m(31.6, -8.0, 31.7, -7.9) == pytest.approx(haversine_m(31.7, -7.9, 31.6, -8.0))
    # 1° de longitude à 60° de latitude vaut la moitié d'un degré à l'équateur.
    assert haversine_m(60, 0, 60, 1) == pytest.approx(111_195.08 / 2, rel=2e-3)


@pytest.mark.parametrize(
    ("lat", "lon", "fragment"),
    [
        (math.nan, -8.0, "non finies"),
        (31.6, math.inf, "non finies"),
        (91.0, -8.0, "latitude"),
        (31.6, -181.0, "longitude"),
        (0.0, 0.0, "(0, 0)"),
    ],
)
def test_invalid_coordinates(lat: float, lon: float, fragment: str) -> None:
    assert fragment in (coordinate_problem(lat, lon) or "")


def test_valid_coordinates() -> None:
    assert coordinate_problem(31.6258, -7.9891) is None


def test_bbox_edges_are_inside() -> None:
    assert inside_bbox(BBOX.south, BBOX.west, BBOX)
    assert inside_bbox(BBOX.north, BBOX.east, BBOX)
    assert not inside_bbox(BBOX.north + 1e-6, -8.0, BBOX)
    assert not inside_bbox(31.6, BBOX.east + 1e-6, BBOX)


def test_grid_finds_exactly_the_same_pairs_as_brute_force() -> None:
    rng = random.Random(42)
    points = [
        (rng.uniform(31.62, 31.64), rng.uniform(-8.00, -7.98)) for _ in range(400)
    ]  # zone dense : environ 2 km x 2 km

    expected = sorted(
        (i, j, haversine_m(*points[i], *points[j]))
        for i in range(len(points))
        for j in range(i + 1, len(points))
        if haversine_m(*points[i], *points[j]) <= 150
    )

    assert pairs_within(points, 150) == expected
    assert expected  # le test a bien des paires à trouver


def test_grid_with_no_point() -> None:
    assert pairs_within([], 150) == []
