"""E5.4 : fiabilité, complétude, qualité, éligibilité, osm_notoriety_proxy, rank_score
(docs/adr/006, D1 et D2)."""

from __future__ import annotations

import copy
import json
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest

from etl.enrich import scoring
from etl.enrich.inputs import load_inputs
from etl.enrich.schema import JoinedPlace
from etl.enrich.scoring import (
    QUALITY_BELOW_MIN,
    EnrichScoreError,
    completeness,
    compute_scores,
    name_languages,
    osm_notoriety_proxy,
    place_scores,
    quantize,
    reliability,
    scoring_parameters,
)
from etl.settings import CurationConfig, RankingWeights
from tests.unit.enrich_helpers import clean_place, hours_record, pid, write_inputs
from tests.unit.transform_helpers import default_config

D = Decimal


def curation(**update: Any) -> CurationConfig:
    return default_config().curation.model_copy(update=update)


def attribute(tag: str, raw: str, status: str = "present") -> dict[str, Any]:
    return {"tag": tag, "value": raw if status == "present" else None, "raw": raw, "status": status}


def joined(
    category: str = "museum",
    *,
    osm_type: str = "node",
    coord_source: str = "node",
    warnings: tuple[str, ...] = (),
    parse_status: str = "missing",
    tags: dict[str, str] | None = None,
    attributes: dict[str, str] | None = None,
    statuses: dict[str, str] | None = None,
) -> JoinedPlace:
    place = clean_place(1, category=category, osm_type=osm_type)
    place["coordinates"]["coord_source"] = coord_source
    place["warnings"] = list(warnings)
    place["tags"].update(tags or {})
    for name, raw in (attributes or {}).items():
        place["attributes"][name] = attribute(name, raw, (statuses or {}).get(name, "present"))
    hours = hours_record(1, category=category, osm_type=osm_type, parse_status=parse_status)
    return JoinedPlace(pid(1, osm_type), category, place, hours, None, ())


FULL_ATTRIBUTES = {
    "description": "Musée",
    "wikidata": "Q1",
    "website": "https://example.org",
    "street": "Rue Riad Zitoun",
    "fee": "yes",
}


# ---------------------------------------------------------------------------
# Fiabilité
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("warnings", "coord_source", "expected"),
    [
        ((), "node", D("1")),
        (("approx_center",), "way_center", D("0.75")),
        (("approx_center",), "relation_center", D("0.75")),
        (("generic_name",), "node", D("0.5")),
        (("generic_name", "approx_center"), "way_center", D("0.25")),
    ],
)
def test_reliability_profiles_of_the_adr(
    warnings: tuple[str, ...], coord_source: str, expected: Decimal
) -> None:
    assert reliability(joined(warnings=warnings, coord_source=coord_source)).score == expected


def test_non_latin_name_is_not_penalised() -> None:
    place = joined(warnings=("no_latin_name",))
    place.place["name"] = {"display": "مقهى", "original": "مقهى"}

    score = reliability(place)

    assert score.score == 1
    assert score.component("name").score == 1


def test_empty_name_scores_zero() -> None:
    place = joined()
    place.place["name"] = {"display": "  ", "original": ""}

    assert reliability(place).component("name").score == 0


def test_unknown_coordinate_source_is_reported() -> None:
    with pytest.raises(EnrichScoreError, match="coord_source"):
        reliability(joined(coord_source="guess"))


# ---------------------------------------------------------------------------
# Complétude
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("parse_status", "expected"),
    [
        ("parsed", D("0.3")),
        ("parsed_with_corrections", D("0.3")),
        ("uninterpretable", D("0.075")),
        ("invalid_syntax", D("0.075")),
        ("missing", D("0")),
    ],
)
def test_hours_component_follows_the_e4_status(parse_status: str, expected: Decimal) -> None:
    assert completeness(joined(parse_status=parse_status)).score == expected


@pytest.mark.parametrize(
    ("attributes", "expected"),
    [
        ({"description": "x"}, D("0.20")),
        ({"wikidata": "Q1"}, D("0.15")),
        ({"wikipedia": "fr:X"}, D("0.15")),
        ({"wikidata": "Q1", "wikipedia": "fr:X"}, D("0.15")),
        ({"website": "https://x"}, D("0.15")),
        ({"phone": "+212 5"}, D("0.15")),
        ({"street": "Derb"}, D("0.10")),
        ({"fee": "no"}, D("0.10")),
        ({"charge": "10 MAD"}, D("0.10")),
        ({"cuisine": "moroccan"}, D("0.10")),
        ({"cuisine": "moroccan", "fee": "no", "charge": "0 MAD"}, D("0.10")),
    ],
)
def test_each_attribute_component_has_its_weight(
    attributes: dict[str, str], expected: Decimal
) -> None:
    assert completeness(joined(attributes=attributes)).score == expected


def test_full_completeness_is_one() -> None:
    assert completeness(joined(parse_status="parsed", attributes=FULL_ATTRIBUTES)).score == 1


@pytest.mark.parametrize("status", ["invalid", "missing"])
def test_attribute_not_validated_by_e3_counts_zero(status: str) -> None:
    place = joined(
        attributes={"phone": "12", "website": "x"},
        statuses=dict.fromkeys(("phone", "website"), status),
    )

    assert completeness(place).component("contact").score == 0


def test_estimated_and_assumed_values_never_count() -> None:
    # Coût et durée estimés, horaires supposés : rien ne vient d'OSM, la complétude vaut 0.
    place = joined("museum", parse_status="missing")

    score = completeness(place)

    assert score.score == 0
    assert all(component.score == 0 for _, component in score.components)


def test_completeness_components_are_in_adr_order() -> None:
    names = [name for name, _ in completeness(joined()).components]

    assert names == ["hours", "description", "reference", "contact", "address", "practical"]


def test_unknown_hours_status_is_reported() -> None:
    place = joined()
    place.hours["opening_hours"]["hours_status"] = "assumed"

    with pytest.raises(EnrichScoreError, match="hours_status"):
        completeness(place)


# ---------------------------------------------------------------------------
# osm_notoriety_proxy
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("tags", "attributes", "expected"),
    [
        ({}, {}, D("0")),
        ({}, {"wikidata": "Q1"}, D("0.35")),
        ({}, {"wikipedia": "fr:X"}, D("0.25")),
        ({"tourism": "attraction"}, {}, D("0.15")),
        ({"tourism": "museum"}, {}, D("0")),
        ({"heritage": "2"}, {}, D("0.15")),
        ({"heritage": "2", "heritage:operator": "unesco"}, {}, D("0.15")),
        ({"name:fr": "a"}, {}, D("0.025")),
        ({"name:fr": "a", "name:en": "b", "name:ar": "c"}, {}, D("0.075")),
    ],
)
def test_notoriety_signals(
    tags: dict[str, str], attributes: dict[str, str], expected: Decimal
) -> None:
    assert osm_notoriety_proxy(joined(tags=tags, attributes=attributes)).score == expected


def test_name_languages_are_capped_at_four() -> None:
    tags = {f"name:{code}": code for code in ("ar", "de", "en", "es", "fr", "it", "zgh")}

    proxy = osm_notoriety_proxy(joined(tags=tags))

    assert proxy.score == D("0.1")
    assert proxy.signals[0].detail.startswith("7 langue(s) du nom, 4 comptée(s) : ar, de, en, es")


def test_numbered_name_keys_are_not_languages() -> None:
    tags = {"name:1": "a", "name:ar:1": "b", "name:etymology": "c", "name:fr": "d", "name": "e"}

    assert name_languages(tags) == ("fr",)
    assert name_languages({"name:ary": "x"}) == ("ary",)


def test_notoriety_reaches_one_with_every_signal() -> None:
    # Avec les points de l'ADR, tous les signaux réunis valent exactement 1 : le plafond à 1
    # n'est qu'une garde si les points changent.
    tags = {"tourism": "attraction", "heritage": "1"}
    tags |= {f"name:{code}": code for code in ("ar", "de", "en", "es", "fr")}
    place = joined(tags=tags, attributes={"wikidata": "Q1", "wikipedia": "fr:X"})

    proxy = osm_notoriety_proxy(place)

    assert [signal.code for signal in proxy.signals] == [
        "wikidata",
        "wikipedia",
        "tourism_attraction",
        "heritage",
        "name_languages",
    ]
    assert sum(signal.points for signal in proxy.signals) == 1
    assert proxy.score == 1


def test_notoriety_is_capped_at_one(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(scoring, "NAME_LANGUAGE_POINTS", D("0.5"))
    place = joined(tags={"name:fr": "a", "name:en": "b"}, attributes={"wikidata": "Q1"})

    proxy = osm_notoriety_proxy(place)

    assert sum(signal.points for signal in proxy.signals) == D("1.35")
    assert proxy.score == 1


def test_invalid_reference_is_not_a_notoriety_signal() -> None:
    place = joined(attributes={"wikidata": "Q?"}, statuses={"wikidata": "invalid"})

    assert osm_notoriety_proxy(place).score == 0


# ---------------------------------------------------------------------------
# Qualité, éligibilité, classement
# ---------------------------------------------------------------------------


def test_quality_and_rank_formulas() -> None:
    place = joined(
        coord_source="way_center",
        warnings=("approx_center",),
        parse_status="uninterpretable",
        tags={"tourism": "attraction", "name:fr": "x"},
        attributes={"wikipedia": "fr:X", "street": "Derb"},
    )

    scores = place_scores(place, curation())

    assert scores.reliability.score == D("0.75")
    assert scores.completeness.score == D("0.075") + D("0.15") + D("0.10")
    assert scores.quality == D("0.5") * D("0.75") + D("0.5") * D("0.325")
    assert scores.osm_notoriety_proxy.score == D("0.425")
    assert scores.rank_score == D("0.75") * scores.quality + D("0.25") * D("0.425")
    assert scores.rank_score == D("0.509375")


def test_rank_score_uses_configured_weights() -> None:
    place = joined(attributes={"wikidata": "Q1"})
    weights = RankingWeights(quality=D("0.7"), osm_notoriety_proxy=D("0.3"))

    scores = place_scores(place, curation(ranking=weights))

    assert scores.rank_score == D("0.7") * scores.quality + D("0.3") * D("0.35")


@pytest.mark.parametrize(
    ("min_quality", "eligible"), [(D("0.5"), True), (D("0.500001"), False), (D("0.499999"), True)]
)
def test_eligibility_threshold_is_inclusive(min_quality: Decimal, eligible: bool) -> None:
    # Nom exploitable, position exacte, aucune complétude : qualité exactement 0,5.
    scores = place_scores(joined(), curation(min_quality=min_quality))

    assert scores.quality == D("0.5")
    assert scores.eligibility.eligible is eligible
    assert bool(scores.eligibility.reasons) is not eligible


def test_ineligible_place_explains_why() -> None:
    scores = place_scores(joined(warnings=("generic_name",)), curation())

    assert scores.quality == D("0.25")
    assert not scores.eligibility.eligible
    (reason,) = scores.eligibility.reasons
    assert reason.code == QUALITY_BELOW_MIN
    assert "0.250000" in reason.message
    assert "0.350000" in reason.message


def test_generic_name_needs_completeness_of_point_two_to_be_eligible() -> None:
    # Profil D1 « nom générique, position exacte » : éligible si C ≥ 0,20.
    eligible = place_scores(
        joined(warnings=("generic_name",), attributes={"description": "x"}), curation()
    )
    ineligible = place_scores(
        joined(warnings=("generic_name",), attributes={"street": "x"}), curation()
    )

    assert eligible.quality == D("0.35")  # 0,25 + 0,5 × 0,20 : exactement le seuil
    assert eligible.eligibility.eligible
    assert ineligible.quality == D("0.30")  # 0,25 + 0,5 × 0,10
    assert not ineligible.eligibility.eligible


def test_quantize_rounds_half_up_to_six_decimals() -> None:
    assert quantize(D("0.1234565")) == D("0.123457")
    assert quantize(D("0.1234564999")) == D("0.123456")
    assert quantize(D("1")) == D("1.000000")


def test_all_published_scores_are_bounded_and_have_six_decimals() -> None:
    places = [
        joined(),
        joined(warnings=("generic_name", "approx_center"), coord_source="relation_center"),
        joined(
            parse_status="parsed",
            attributes=FULL_ATTRIBUTES | {"wikipedia": "fr:X"},
            tags={"tourism": "attraction", "heritage": "1", "name:fr": "a", "name:en": "b"},
        ),
    ]
    for place in places:
        scores = place_scores(place, curation())
        values = [
            scores.reliability.score,
            scores.completeness.score,
            scores.quality,
            scores.osm_notoriety_proxy.score,
            scores.rank_score,
        ]
        values += [
            c.score for _, c in scores.reliability.components + scores.completeness.components
        ]
        for value in values:
            assert D(0) <= value <= 1
            assert value.as_tuple().exponent >= -6


def test_input_records_are_not_modified() -> None:
    place = joined(parse_status="parsed", attributes=FULL_ATTRIBUTES, tags={"name:fr": "x"})
    before = (copy.deepcopy(place.place), copy.deepcopy(place.hours))

    place_scores(place, curation())

    assert (place.place, place.hours) == before


# ---------------------------------------------------------------------------
# Ensemble des lieux et sérialisation
# ---------------------------------------------------------------------------


def test_compute_scores_covers_every_place_in_order_and_is_deterministic(tmp_path: Path) -> None:
    write_inputs(tmp_path)
    inputs = load_inputs(tmp_path)

    first = compute_scores(inputs, curation())
    second = compute_scores(inputs, curation())

    assert tuple(s.place_id for s in first) == inputs.place_ids()
    assert first == second
    dump = json.dumps([s.to_dict() for s in first], ensure_ascii=False, sort_keys=True)
    assert dump == json.dumps([s.to_dict() for s in second], ensure_ascii=False, sort_keys=True)
    by_id = {s.place_id: s for s in first}
    assert by_id[pid(4)].completeness.component("hours").score == 1
    assert by_id[pid(3)].completeness.component("hours").score == D("0.25")
    assert by_id[pid(5, "way")].completeness.component("hours").score == 0


def test_to_dict_layout() -> None:
    place = joined(tags={"tourism": "attraction"}, attributes={"wikidata": "Q1"})

    data = place_scores(place, curation()).to_dict()

    assert set(data) == {"scores", "eligibility"}
    assert set(data["scores"]) == {
        "reliability",
        "completeness",
        "quality",
        "osm_notoriety_proxy",
        "rank_score",
    }
    assert data["scores"]["reliability"]["components"]["position"] == {
        "score": 1,
        "basis": "position exacte (node)",
    }
    assert data["scores"]["osm_notoriety_proxy"] == {
        "score": 0.5,
        "signals": [
            {"code": "wikidata", "points": 0.35, "detail": "tag wikidata"},
            {"code": "tourism_attraction", "points": 0.15, "detail": "tourism=attraction"},
        ],
    }
    assert data["eligibility"] == {"eligible": True, "reasons": []}
    json.dumps(data)  # sérialisable sans encodeur spécial


def test_scoring_parameters_document_the_applied_rules() -> None:
    parameters = scoring_parameters(curation())

    assert parameters["min_quality"] == 0.35
    assert parameters["ranking_weights"] == {"quality": 0.75, "osm_notoriety_proxy": 0.25}
    assert parameters["decimal_places"] == 6
    assert parameters["completeness"]["weights"] == {
        "hours": 0.3,
        "description": 0.2,
        "reference": 0.15,
        "contact": 0.15,
        "address": 0.1,
        "practical": 0.1,
    }
    assert sum(D(str(w)) for w in parameters["completeness"]["weights"].values()) == 1
    assert "popularit" not in json.dumps(parameters, ensure_ascii=False).replace(
        "pas une popularité réelle", ""
    )
    assert len(parameters["tourism_relevance_rules"]) == 4
