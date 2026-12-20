"""E5.4 : pertinence touristique (docs/adr/006, D1)."""

from __future__ import annotations

import copy
from pathlib import Path
from typing import Any

import pytest

from etl.enrich.inputs import load_inputs
from etl.enrich.relevance import (
    EnrichRelevanceError,
    attribute_present,
    compute_relevance,
    heritage_keys,
    relevance_rules,
    tourism_relevance,
)
from etl.enrich.schema import JoinedPlace
from tests.unit.enrich_helpers import clean_place, hours_record, pid, write_inputs


def attribute(tag: str, raw: str, status: str = "present") -> dict[str, Any]:
    return {"tag": tag, "value": raw if status == "present" else None, "raw": raw, "status": status}


def joined(
    category: str = "monument",
    *,
    tags: dict[str, str] | None = None,
    attributes: dict[str, str] | None = None,
    statuses: dict[str, str] | None = None,
) -> JoinedPlace:
    place = clean_place(1, category=category)
    place["tags"].update(tags or {})
    for name, raw in (attributes or {}).items():
        place["attributes"][name] = attribute(name, raw, (statuses or {}).get(name, "present"))
    return JoinedPlace(pid(1), category, place, hours_record(1, category=category), None, ())


@pytest.mark.parametrize("access", ["private", "no"])
@pytest.mark.parametrize("category", ["restaurant", "monument", "museum"])
def test_closed_access_is_not_relevant_before_any_other_rule(category: str, access: str) -> None:
    place = joined(
        category,
        tags={"access": access, "tourism": "attraction", "historic": "monument"},
        attributes={"wikidata": "Q1"},
    )

    relevance = tourism_relevance(place)

    assert relevance.value == "not_relevant"
    assert relevance.signals == (f"access={access}",)


def test_access_customers_is_not_an_exclusion() -> None:
    # Palais Bahia (relation/7117612) : access=customers désigne les visiteurs payants.
    place = joined("monument", tags={"access": "customers", "historic": "castle"})

    assert tourism_relevance(place).value == "primary"


@pytest.mark.parametrize("access", ["yes", "permissive", "customers", "destination"])
def test_other_access_values_do_not_change_relevance(access: str) -> None:
    assert tourism_relevance(joined("garden_park", tags={"access": access})).value == "secondary"


@pytest.mark.parametrize("category", ["restaurant", "cafe"])
def test_food_categories_are_service_even_with_tourism_signals(category: str) -> None:
    place = joined(category, tags={"tourism": "attraction"}, attributes={"wikidata": "Q1"})

    relevance = tourism_relevance(place)

    assert relevance.value == "service"
    assert relevance.signals == (f"category={category}",)


@pytest.mark.parametrize(
    ("tags", "attributes", "signal"),
    [
        ({"tourism": "attraction"}, {}, "tourism=attraction"),
        ({"tourism": "museum"}, {}, "tourism=museum"),
        ({"tourism": "gallery"}, {}, "tourism=gallery"),
        ({"tourism": "viewpoint"}, {}, "tourism=viewpoint"),
        ({"historic": "yes"}, {}, "historic=yes"),
        ({"heritage": "2"}, {}, "heritage=2"),
        ({"heritage:operator": "unesco"}, {}, "heritage:operator=unesco"),
        ({}, {"wikidata": "Q123"}, "wikidata"),
        ({}, {"wikipedia": "fr:Koutoubia"}, "wikipedia"),
    ],
)
def test_each_explicit_signal_makes_a_place_primary(
    tags: dict[str, str], attributes: dict[str, str], signal: str
) -> None:
    relevance = tourism_relevance(joined("souk_craft", tags=tags, attributes=attributes))

    assert relevance.value == "primary"
    assert relevance.signals == (signal,)


@pytest.mark.parametrize(
    "tags",
    [
        {"tourism": "hotel"},
        {"tourism": "information"},
        {"historic:civilization": "almohad"},  # seule la clé historic compte
        {"name:fr": "Jardin", "name:en": "Garden"},
    ],
)
def test_places_without_explicit_signal_are_secondary(tags: dict[str, str]) -> None:
    relevance = tourism_relevance(joined("garden_park", tags=tags))

    assert relevance.value == "secondary"
    assert relevance.signals == ("category=garden_park",)


@pytest.mark.parametrize("status", ["invalid", "missing"])
def test_reference_that_is_not_present_is_not_a_signal(status: str) -> None:
    place = joined("museum", attributes={"wikidata": "Q?"}, statuses={"wikidata": status})

    assert tourism_relevance(place).value == "secondary"
    assert not attribute_present(place, "wikidata")


def test_signals_are_listed_in_a_fixed_order() -> None:
    place = joined(
        "monument",
        tags={"heritage:website": "x", "historic": "castle", "tourism": "museum", "heritage": "1"},
        attributes={"wikipedia": "fr:X", "wikidata": "Q1"},
    )

    assert tourism_relevance(place).signals == (
        "tourism=museum",
        "historic=castle",
        "heritage=1",
        "heritage:website=x",
        "wikidata",
        "wikipedia",
    )


def test_heritage_keys_are_sorted_prefix_matches() -> None:
    tags = {"heritage:operator": "a", "name": "x", "heritage": "2", "old_heritage": "b"}

    assert heritage_keys(tags) == ("heritage", "heritage:operator")


def test_relevance_does_not_depend_on_quality_or_notoriety() -> None:
    # Un lieu sans aucune information est secondary ; un lieu très renseigné sans signal aussi.
    poor = joined("hammam_spa")
    rich = joined(
        "hammam_spa",
        tags={"name:fr": "a", "name:en": "b", "name:es": "c", "name:de": "d"},
        attributes={"description": "x", "website": "https://x", "street": "rue", "fee": "yes"},
    )

    assert tourism_relevance(poor).value == tourism_relevance(rich).value == "secondary"


def test_malformed_tags_are_reported() -> None:
    place = joined()
    broken = dict(place.place, tags=None)

    with pytest.raises(EnrichRelevanceError, match="tags"):
        tourism_relevance(JoinedPlace(place.place_id, place.category, broken, {}, None, ()))


def test_input_records_are_not_modified() -> None:
    place = joined("monument", tags={"historic": "castle"}, attributes={"wikidata": "Q1"})
    before = copy.deepcopy(place.place)

    tourism_relevance(place)

    assert place.place == before


def test_compute_relevance_covers_every_place_in_order(tmp_path: Path) -> None:
    write_inputs(tmp_path)
    inputs = load_inputs(tmp_path)

    results = compute_relevance(inputs)

    assert tuple(r.place_id for r in results) == inputs.place_ids()
    assert {r.place_id: r.value for r in results} == {
        pid(1): "service",
        pid(2): "service",
        pid(3): "secondary",
        pid(4): "service",
        pid(5, "way"): "secondary",
    }
    assert results == compute_relevance(inputs)


def test_to_dict_and_rules() -> None:
    relevance = tourism_relevance(joined("monument", tags={"historic": "castle"}))

    assert relevance.to_dict() == {"value": "primary", "signals": ["historic=castle"]}
    assert [rule["value"] for rule in relevance_rules()] == [
        "not_relevant",
        "service",
        "primary",
        "secondary",
    ]
