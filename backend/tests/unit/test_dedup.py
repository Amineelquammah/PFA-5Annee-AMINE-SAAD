"""Dédoublonnage : fusion sûre, ambiguë ou distincts ; fusion traçable ; décisions humaines."""

from __future__ import annotations

import random

import pytest

from etl.transform.decisions import ReviewDecision, ReviewDecisions
from etl.transform.dedup import Outcome, assess_pair, deduplicate, phone_key, website_domain
from etl.transform.provenance import FieldStatus
from etl.transform.validate import Candidate
from tests.unit.transform_helpers import DEDUP, candidate, priorities


def run(*cands: Candidate, decisions: ReviewDecisions | None = None):
    return deduplicate(cands, DEDUP, priorities(), decisions)


def outcome(a: Candidate, b: Candidate) -> Outcome:
    from etl.transform.geo import haversine_m

    return assess_pair(a, b, haversine_m(a.lat, a.lon, b.lat, b.lon), DEDUP).outcome


# --- fusions sûres ----------------------------------------------------------------


def test_identical_restaurants_at_the_same_point_are_merged() -> None:
    result = run(candidate(14325602201, "O'Paris Go"), candidate(14325602202, "O'Paris Go"))

    assert len(result.places) == 1
    (group,) = result.merged
    assert group.members == ("node/14325602201", "node/14325602202")
    assert group.decided_by == "auto"
    criteria = group.pairs[0].criteria
    assert criteria["distance_m"] == 0
    assert criteria["name_similarity"] == 1
    assert criteria["same_category"] is True
    assert result.ambiguous == ()


def test_node_and_building_of_the_same_cafe_are_merged() -> None:
    node = candidate(660578110, "Café des Epices", "cafe")
    way = candidate(491675486, "Café des épices", "cafe", meters_north=2, osm_type="way")

    result = run(node, way)

    assert len(result.places) == 1
    assert result.merged[0].primary == "way/491675486"  # voie avant nœud à égalité


def test_same_wikidata_replaces_the_name_criterion_within_50_m() -> None:
    latin = candidate(1, "Bab Agnaou", "monument", wikidata="Q2879428")
    arabic = candidate(2, "باب أكناو", "monument", meters_north=30, wikidata="Q2879428")

    result = run(latin, arabic)

    assert len(result.places) == 1
    assert "wikidata Q2879428" in " ".join(result.merged[0].reasons)


# --- jamais de fusion sur la seule proximité -----------------------------------------


def test_different_names_at_zero_meters_are_never_merged() -> None:
    result = run(candidate(1, "Café Atlas", "cafe"), candidate(2, "Le Foundouk", "cafe"))

    assert len(result.places) == 2
    assert result.merged == ()
    assert result.ambiguous == ()


def test_far_apart_namesakes_are_distinct() -> None:
    result = run(candidate(1, "Le Jardin"), candidate(2, "Le Jardin", meters_north=200))

    assert (len(result.places), result.merged, result.ambiguous) == (2, (), ())


# --- cas ambigus : rien n'est fusionné, tout est signalé ---------------------------------


@pytest.mark.parametrize(
    ("a", "b", "reason"),
    [
        pytest.param(
            lambda: candidate(1, "Vis ta vie", "cafe"),
            lambda: candidate(2, "Vis ta vie", "restaurant", meters_north=20),
            "catégories différentes",
            id="même-nom-catégories-différentes",
        ),
        pytest.param(
            lambda: candidate(1, "Café Kessabine Medina"),
            lambda: candidate(2, "Café Kessabine", meters_north=27),
            "sous le seuil",
            id="noms-proches",
        ),
        pytest.param(
            lambda: candidate(1, "Le Jardin"),
            lambda: candidate(2, "Le Jardin", meters_north=120),
            "distance",
            id="même-nom-à-120-m",
        ),
        pytest.param(
            lambda: candidate(1, "Agnaou"),
            lambda: candidate(2, "Restaurant Agnaou", meters_north=20),
            "mots génériques",
            id="même-nom-sans-mots-génériques",
        ),
        pytest.param(
            lambda: candidate(1, "Le Jardin", website="https://lejardin.ma"),
            lambda: candidate(2, "Le Jardin", meters_north=10, website="http://autre-site.com"),
            "conflit : website",
            id="sites-web-différents",
        ),
        pytest.param(
            lambda: candidate(1, "Atlas", phone="+212 524 38 95 64"),
            lambda: candidate(2, "Atlas", meters_north=5, phone="0661 23 45 67"),
            "conflit : phone",
            id="téléphones-différents",
        ),
        pytest.param(
            lambda: candidate(1, "Atlas", "museum", wikidata="Q1"),
            lambda: candidate(2, "Atlas", "museum", meters_north=5, wikidata="Q2"),
            "conflit : wikidata",
            id="wikidata-différents",
        ),
        pytest.param(
            lambda: candidate(1, "Bab Agnaou", "monument", wikidata="Q2879428"),
            lambda: candidate(2, "باب أكناو", "monument", meters_north=80, wikidata="Q2879428"),
            "même wikidata",
            id="même-wikidata-à-80-m",
        ),
        pytest.param(
            lambda: candidate(1, "Musée de Marrakech", "museum", wikidata="Q3"),
            lambda: candidate(2, "Café du Musée", "cafe", meters_north=5000, wikidata="Q3"),
            "même wikidata",
            id="même-wikidata-très-loin",
        ),
    ],
)
def test_ambiguous_pairs_are_kept_separate_and_reported(a, b, reason: str) -> None:
    first, second = a(), b()

    result = run(first, second)

    assert len(result.places) == 2  # les deux lieux sont conservés
    assert result.merged == ()
    (group,) = result.ambiguous
    assert group.members == tuple(sorted((first.ref, second.ref), key=lambda r: int(r[5:])))
    assert reason in " ".join(group.reasons)


def test_same_phone_written_differently_is_not_a_conflict() -> None:
    a = candidate(1, "Atlas", phone="+212 524 38 95 64")
    b = candidate(2, "Atlas", meters_north=5, phone="0524-389564")

    assert outcome(a, b) is Outcome.MERGE


def test_identifier_normalisation() -> None:
    assert phone_key("+212 5 24 38 95 64") == phone_key("05 24 38 95 64") == "524389564"
    assert phone_key("12") is None
    assert website_domain("https://www.atlas.ma/menu?x=1") == website_domain("atlas.ma")
    assert website_domain(None) is None


def test_chain_of_merges_is_downgraded_to_ambiguous() -> None:
    a = candidate(1, "Dar Lhssira")
    b = candidate(2, "Dar Lhssira", meters_north=40)
    c = candidate(3, "Dar Lhssira", meters_north=80)  # a-c : 80 m, au-delà du seuil

    result = run(a, b, c)

    assert len(result.places) == 3
    assert result.merged == ()
    (group,) = result.ambiguous
    assert group.decided_by == "chain"
    assert group.members == ("node/1", "node/2", "node/3")
    assert any("node/1 et node/3" in r for r in group.reasons)


# --- fusion traçable ----------------------------------------------------------------


def test_primary_choice_is_deterministic_whatever_the_input_order() -> None:
    cands = [
        candidate(30, "Musée Dar Si Saïd", "museum"),
        candidate(20, "Musée Dar Si Said", "museum", meters_north=10, osm_type="way"),
        candidate(10, "Musee Dar Si Said", "museum", meters_north=5, wikidata="Q3329614"),
    ]
    primaries = set()
    for seed in range(5):
        random.Random(seed).shuffle(cands)
        primaries.add(run(*cands).merged[0].primary)

    assert primaries == {"node/10"}  # wikidata d'abord


def test_merge_keeps_every_original_value_and_its_source() -> None:
    a = candidate(1, "Atlas", cuisine="moroccan", opening_hours="Mo-Su 10:00-22:00")
    b = candidate(2, "Atlas", meters_north=5, cuisine="italian", website="atlas.ma")

    (place,) = run(a, b).places

    # Attribut en conflit : une valeur retenue, l'autre conservée avec sa source.
    cuisine = place.attributes["cuisine"]
    assert (cuisine.value, cuisine.provenance.source) == ("moroccan", "osm:node/1")
    assert [(alt.value, alt.provenance.source) for alt in cuisine.alternatives] == [
        ("italian", "osm:node/2")
    ]
    assert "conflict_cuisine" in place.warnings
    assert place.tag_conflicts["cuisine"] == (("moroccan", "osm:node/1"), ("italian", "osm:node/2"))
    # Attribut présent seulement dans la source secondaire : retenu avec SA provenance.
    website = place.attributes["website"]
    assert (website.value, website.provenance.source) == ("atlas.ma", "osm:node/2")
    assert place.tags["website"] == "atlas.ma"
    assert place.tag_origins == {"website": "osm:node/2"}
    # Tags d'origine de chaque source conservés intégralement.
    assert [(s.source.ref, s.role) for s in place.sources] == [
        ("node/1", "primary"),
        ("node/2", "merged"),
    ]
    assert place.sources[1].tags == b.tags
    assert place.name_alternatives == (("Atlas", "osm:node/2"),)
    assert "merged" in place.warnings


def test_identical_values_are_kept_as_alternatives_without_conflict() -> None:
    a = candidate(1, "Atlas", cuisine="moroccan")
    b = candidate(2, "Atlas", meters_north=5, cuisine="Moroccan")

    (place,) = run(a, b).places

    assert len(place.attributes["cuisine"].alternatives) == 1
    assert "conflict_cuisine" not in place.warnings


def test_invalid_value_is_used_only_when_no_valid_one_exists() -> None:
    a = candidate(1, "Atlas", wikidata="pas-un-id")
    b = candidate(2, "Atlas", meters_north=5)

    attr = run(a, b).places[0].attributes["wikidata"]

    assert attr.status is FieldStatus.INVALID
    assert attr.raw == "pas-un-id"


def test_merged_place_collects_the_categories_of_all_sources() -> None:
    a = candidate(1, "Dar Cherifa", "museum", amenity="restaurant")
    b = candidate(2, "Dar Cherifa", "museum", meters_north=3)

    (place,) = run(a, b).places

    assert place.category == "museum"
    assert place.other_categories == ("restaurant",)


# --- décisions humaines -------------------------------------------------------------


def decisions(*items: tuple[list[str], str]) -> ReviewDecisions:
    return ReviewDecisions(
        version=1,
        decisions=tuple(ReviewDecision(members=m, action=a, reason="vérifié") for m, a in items),
    )


def test_manual_merge_of_an_ambiguous_pair() -> None:
    a = candidate(1, "Vis ta vie", "cafe")
    b = candidate(2, "Vis ta vie", "restaurant", meters_north=20)

    result = run(a, b, decisions=decisions((["node/2", "node/1"], "merge")))

    assert len(result.places) == 1
    assert result.merged[0].decided_by == "manual"
    assert result.ambiguous == ()
    assert result.decisions[0].applied is True


def test_manual_keep_separate_overrides_an_automatic_merge() -> None:
    a = candidate(1, "O'Paris Go")
    b = candidate(2, "O'Paris Go")

    result = run(a, b, decisions=decisions((["node/1", "node/2"], "keep_separate")))

    assert len(result.places) == 2
    assert result.merged == ()


def test_obsolete_decision_is_reported_not_applied() -> None:
    a = candidate(1, "Atlas")

    result = run(a, decisions=decisions((["node/1", "node/999"], "merge")))

    assert len(result.places) == 1
    (outcome_,) = result.decisions
    assert outcome_.applied is False
    assert "node/999" in outcome_.detail
