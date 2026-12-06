from __future__ import annotations

import pytest

from etl.extract.query_builder import build_category_query, condition_filter, query_sha256
from etl.settings import DEFAULT_CONFIG_DIR, BBox, EtlConfig, OsmCondition, load_etl_config


@pytest.fixture(scope="module")
def config() -> EtlConfig:
    return load_etl_config(DEFAULT_CONFIG_DIR)


def test_query_has_json_output_timeout_bbox_and_center_output(config: EtlConfig) -> None:
    query = build_category_query(config.categories.get("museum"), config.pipeline.area.bbox, 90)

    assert query.startswith("[out:json][timeout:90][bbox:31.54,-8.09,31.72,-7.88];")
    assert query.rstrip().endswith("out center tags;")


def test_one_statement_per_rule_covering_nodes_ways_and_relations(config: EtlConfig) -> None:
    souk = config.categories.get("souk_craft")
    query = build_category_query(souk, config.pipeline.area.bbox, 90)

    assert query.count("  nwr[") == len(souk.osm_rules) == 3


@pytest.mark.parametrize(
    ("condition", "expected"),
    [
        pytest.param(OsmCondition(key="historic", values=None), '["historic"]', id="étoile"),
        pytest.param(
            OsmCondition(key="amenity", values=("cafe",)), '["amenity"="cafe"]', id="une-valeur"
        ),
        pytest.param(
            OsmCondition(key="tourism", values=("museum", "gallery")),
            '["tourism"~"^(museum|gallery)$"]',
            id="motif-ancré",
        ),
        pytest.param(
            OsmCondition(key="name:fr", values=('a"b',)), '["name:fr"="a\\"b"]', id="guillemets"
        ),
        pytest.param(
            OsmCondition(key="shop", values=("a.b", "c+d")),
            '["shop"~"^(a\\\\.b|c\\\\+d)$"]',
            id="caractères-spéciaux-regex",
        ),
    ],
)
def test_condition_filter(condition: OsmCondition, expected: str) -> None:
    assert condition_filter(condition) == expected


def test_rule_with_several_conditions_combines_them_with_and(config: EtlConfig) -> None:
    query = build_category_query(
        config.categories.get("religious_site"), config.pipeline.area.bbox, 90
    )

    assert '  nwr["amenity"="place_of_worship"]["historic"];' in query


def test_query_is_deterministic_and_hash_changes_with_rules(config: EtlConfig) -> None:
    bbox = config.pipeline.area.bbox
    museum = config.categories.get("museum")

    first = build_category_query(museum, bbox, 90)
    assert first == build_category_query(museum, bbox, 90)
    assert query_sha256(first) == query_sha256(build_category_query(museum, bbox, 90))
    assert query_sha256(first) != query_sha256(build_category_query(museum, bbox, 60))
    other_bbox = BBox(south=31.0, west=-8.0, north=31.5, east=-7.5)
    assert query_sha256(first) != query_sha256(build_category_query(museum, other_bbox, 90))
