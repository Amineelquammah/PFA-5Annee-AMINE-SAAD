"""E5.6 : sélection finale du catalogue (docs/adr/006, D4.5 et D5)."""

from __future__ import annotations

import dataclasses
import json
from dataclasses import dataclass
from decimal import Decimal
from typing import Any

import pytest

from etl.enrich.decisions import CatalogueDecisions, apply_decisions, curation_counts
from etl.enrich.relevance import TourismRelevance
from etl.enrich.schema import DuplicateGroup, EnrichInputs, JoinedPlace
from etl.enrich.scoring import Eligibility, EligibilityReason, PlaceScores, place_scores
from etl.enrich.selection import (
    REASON_PRIORITY,
    SelectionError,
    SelectionResult,
    select_catalogue,
)
from etl.settings import CurationConfig
from tests.unit.enrich_helpers import RUN_ID, clean_place, hours_record, pid
from tests.unit.transform_helpers import default_config

FOOD = {"restaurant", "cafe"}

# Configuration réduite et cohérente (contrôles D5) : objectif 10, part max 5, plafond food 4.
SMALL_CURATION: dict[str, Any] = {
    "version": 1,
    "catalogue": {"min_total": 5, "target_total": 10, "max_total": 20},
    "min_quality": 0.35,
    "ranking": {"quality": 0.75, "osm_notoriety_proxy": 0.25},
    "diversity": {
        "max_share_per_category": 0.5,
        "group_caps": {"food": {"categories": ["restaurant", "cafe"], "max_share": 0.4}},
        "per_category": {
            "museum": {"min": 1, "target": 3, "max": 5},
            "monument": {"min": 1, "target": 2, "max": 4},
            "restaurant": {"min": 1, "target": 2, "max": 3},
            "cafe": {"min": 0, "target": 1, "max": 2},
        },
    },
}


def small_curation(**changes: Any) -> CurationConfig:
    data = json.loads(json.dumps(SMALL_CURATION))
    for path, value in changes.items():
        node = data
        *parents, last = path.split("__")
        for part in parents:
            node = node[part]
        node[last] = value
    return CurationConfig.model_validate(data)


@dataclass(frozen=True)
class Spec:
    osm_id: int
    category: str
    rank: str
    eligible: bool = True
    relevance: str | None = None  # défaut : service pour food, primary sinon


_BASE: PlaceScores | None = None


def _base_scores() -> PlaceScores:
    global _BASE
    if _BASE is None:
        place = clean_place(1)
        _BASE = place_scores(
            JoinedPlace(pid(1), "restaurant", place, hours_record(1), None, ()),
            default_config().curation,
        )
    return _BASE


def scores_of(spec: Spec) -> PlaceScores:
    eligibility = (
        Eligibility(True, ())
        if spec.eligible
        else Eligibility(False, (EligibilityReason("quality_below_min", "qualité faible"),))
    )
    return dataclasses.replace(
        _base_scores(),
        place_id=pid(spec.osm_id),
        rank_score=Decimal(spec.rank),
        eligibility=eligibility,
    )


def relevance_of(spec: Spec) -> TourismRelevance:
    value = spec.relevance or ("service" if spec.category in FOOD else "primary")
    return TourismRelevance(pid(spec.osm_id), value, ())  # type: ignore[arg-type]


def build_inputs(specs: list[Spec], pairs: list[tuple[int, int]] | None = None) -> EnrichInputs:
    groups = []
    group_ids: dict[str, list[str]] = {}
    for a, b in pairs or ():
        members = tuple(sorted((pid(a), pid(b))))
        group_id = "ambiguous:" + "+".join(members)
        groups.append(DuplicateGroup(group_id, "ambiguous", members, None, "auto", (), {}))
        for member in members:
            group_ids.setdefault(member, []).append(group_id)
    places = []
    for spec in sorted(specs, key=lambda s: pid(s.osm_id)):
        place_id = pid(spec.osm_id)
        record = clean_place(spec.osm_id, category=spec.category)
        places.append(
            JoinedPlace(
                place_id,
                spec.category,
                record,
                hours_record(spec.osm_id, category=spec.category),
                None,
                tuple(sorted(group_ids.get(place_id, ()))),
            )
        )
    return EnrichInputs(
        RUN_ID, (), tuple(places), (), tuple(sorted(groups, key=lambda g: g.group_id))
    )


def run(
    specs: list[Spec],
    pairs: list[tuple[int, int]] | None = None,
    decisions: list[dict[str, Any]] | None = None,
    curation: CurationConfig | None = None,
) -> SelectionResult:
    inputs = build_inputs(specs, pairs)
    loaded = CatalogueDecisions.model_validate({"version": 1, "decisions": decisions or []})
    return select_catalogue(
        inputs,
        [scores_of(s) for s in specs],
        [relevance_of(s) for s in specs],
        apply_decisions(inputs, loaded),
        curation or small_curation(),
    )


def selected(result: SelectionResult) -> list[int]:
    return sorted(int(p.place_id.rsplit("/", 1)[1]) for p in result.selected)


def rejected(result: SelectionResult) -> dict[int, tuple[str, tuple[str, ...]]]:
    return {int(r.place_id.rsplit("/", 1)[1]): (r.reason, r.reasons) for r in result.rejected}


def component_of(result: SelectionResult, osm_id: int) -> Any:
    return next(c for c in result.components if pid(osm_id) in c.members)


# Socle : un lieu par catégorie, pour que les minimums soient atteignables.
BASE = [
    Spec(901, "museum", "0.5"),
    Spec(902, "monument", "0.5"),
    Spec(903, "restaurant", "0.5"),
]


# ---------------------------------------------------------------------------
# Ambiguïtés
# ---------------------------------------------------------------------------


def test_component_keeps_its_best_candidate_and_blocks_the_others() -> None:
    specs = [*BASE, Spec(101, "museum", "0.7"), Spec(102, "museum", "0.9")]

    result = run(specs, pairs=[(101, 102)])

    component = component_of(result, 101)
    assert component.representatives == (pid(102),)
    assert [(b.place_id, b.kept) for b in component.blocked] == [(pid(101), (pid(102),))]
    assert 102 in selected(result) and 101 not in selected(result)
    assert rejected(result)[101] == ("ambiguous_blocked", ("ambiguous_blocked",))


def test_component_without_candidate_has_no_representative() -> None:
    specs = [*BASE, Spec(101, "museum", "0.7", eligible=False), Spec(102, "museum", "0.9")]
    decisions = [{"action": "exclude", "place_id": pid(102), "reason": "fermé"}]

    result = run(specs, pairs=[(101, 102)], decisions=decisions)

    component = component_of(result, 101)
    assert component.candidates == ()
    assert component.representatives == ()
    assert component.blocked == ()
    assert rejected(result)[101][0] == "not_eligible"
    assert rejected(result)[102][0] == "decision_excluded"


def test_representative_is_chosen_among_candidates_only() -> None:
    # Le meilleur membre n'est pas éligible : le suivant devient représentant.
    specs = [
        *BASE,
        Spec(101, "museum", "0.95", eligible=False),
        Spec(102, "museum", "0.6"),
        Spec(103, "museum", "0.4"),
    ]

    result = run(specs, pairs=[(101, 102), (102, 103)])

    component = component_of(result, 101)
    assert component.candidates == (pid(102), pid(103))
    assert component.representatives == (pid(102),)
    assert rejected(result)[101] == ("not_eligible", ("not_eligible",))
    assert rejected(result)[103][0] == "ambiguous_blocked"


def test_equal_rank_scores_are_broken_by_place_id() -> None:
    specs = [*BASE, Spec(202, "museum", "0.7"), Spec(201, "museum", "0.7")]

    result = run(specs, pairs=[(201, 202)])

    assert component_of(result, 201).representatives == (pid(201),)  # osm:node/201 < /202


def test_place_id_tie_break_is_textual() -> None:
    # Ordre explicite et stable : comparaison des chaînes (osm:node/10 < osm:node/9).
    specs = [*BASE, Spec(9, "museum", "0.7"), Spec(10, "museum", "0.7")]

    result = run(specs, pairs=[(9, 10)])

    assert component_of(result, 9).representatives == (pid(10),)


def test_azalai_triangle_keeps_a_single_representative() -> None:
    specs = [
        *BASE,
        Spec(11, "restaurant", "0.618750"),
        Spec(12, "restaurant", "0.468750"),
        Spec(13, "restaurant", "0.375"),
    ]

    result = run(specs, pairs=[(11, 12), (11, 13), (12, 13)])

    component = component_of(result, 11)
    assert component.representatives == (pid(11),)
    assert [b.place_id for b in component.blocked] == [pid(12), pid(13)]


def test_falafil_chain_keeps_a_single_representative() -> None:
    # 21 et 23 ne sont pas directement ambigus, mais 22 les relie : une seule composante.
    specs = [
        *BASE,
        Spec(21, "restaurant", "0.375"),
        Spec(22, "restaurant", "0.375"),
        Spec(23, "restaurant", "0.375"),
    ]

    result = run(specs, pairs=[(21, 22), (22, 23)])

    component = component_of(result, 23)
    assert component.representatives == (pid(21),)  # égalité : place_id le plus petit
    assert [b.place_id for b in component.blocked] == [pid(22), pid(23)]
    assert rejected(result)[23][0] == "ambiguous_blocked"


def test_keep_separate_members_can_be_retained_together() -> None:
    # Triangle 31-32-33 ; 31 et 33 déclarés distincts. Ordre : 31, 32, 33.
    specs = [
        *BASE,
        Spec(31, "museum", "0.9"),
        Spec(32, "museum", "0.8"),
        Spec(33, "museum", "0.7"),
    ]
    decisions = [{"action": "keep_separate", "members": [pid(31), pid(33)], "reason": "deux"}]

    result = run(specs, pairs=[(31, 32), (31, 33), (32, 33)], decisions=decisions)

    component = component_of(result, 31)
    assert component.separated == ((pid(31), pid(33)),)
    assert component.representatives == (pid(31), pid(33))
    assert [(b.place_id, b.kept) for b in component.blocked] == [(pid(32), (pid(31),))]
    assert {31, 33} <= set(selected(result))


def test_keep_separate_cuts_links_before_components_are_formed() -> None:
    # 41 est déclaré distinct de 42 et de 43 : E5.5 résout ces deux groupes, 41 sort de toute
    # composante et peut être retenu ; 42 et 43 restent ambigus entre eux.
    specs = [
        *BASE,
        Spec(41, "museum", "0.9"),
        Spec(42, "museum", "0.8"),
        Spec(43, "museum", "0.7"),
    ]
    decisions = [
        {"action": "keep_separate", "members": [pid(41), pid(42)], "reason": "a"},
        {"action": "keep_separate", "members": [pid(41), pid(43)], "reason": "b"},
    ]

    result = run(specs, pairs=[(41, 42), (42, 43), (41, 43)], decisions=decisions)

    (component,) = result.components
    assert component.members == (pid(42), pid(43))
    assert component.representatives == (pid(42),)
    assert [(b.place_id, b.kept) for b in component.blocked] == [(pid(43), (pid(42),))]
    assert {41, 42} <= set(selected(result))
    assert rejected(result)[43][0] == "ambiguous_blocked"


def test_cross_category_component_and_no_replacement_when_category_is_full() -> None:
    # Musée 51 (meilleur) contre café 52. Le musée est retenu comme représentant AVANT les
    # quotas ; la catégorie museum est déjà pleine (max 5) : il n'est pas sélectionné, et le café
    # reste bloqué (pas de remplacement après les quotas).
    museums = [Spec(600 + i, "museum", "0.99") for i in range(5)]
    specs = [*BASE, *museums, Spec(51, "museum", "0.8"), Spec(52, "cafe", "0.95")]

    result = run(specs, pairs=[(51, 52)])

    component = component_of(result, 51)
    assert component.representatives == (pid(52),)  # le café a le meilleur rank_score
    specs[-1] = Spec(52, "cafe", "0.7")
    result = run(specs, pairs=[(51, 52)])
    component = component_of(result, 51)
    assert component.representatives == (pid(51),)
    assert rejected(result)[51][0] == "category_full"
    assert rejected(result)[52] == ("ambiguous_blocked", ("ambiguous_blocked",))


# ---------------------------------------------------------------------------
# Phases et quotas
# ---------------------------------------------------------------------------


def test_minimums_come_first_then_targets_then_fill() -> None:
    specs = [
        Spec(101, "museum", "0.9"),
        Spec(102, "museum", "0.85"),
        Spec(103, "museum", "0.8"),
        Spec(104, "museum", "0.75"),
        Spec(201, "monument", "0.3"),  # mal classé, mais requis par le minimum
        Spec(202, "monument", "0.2"),
        Spec(301, "restaurant", "0.1"),
    ]

    result = run(specs)

    phase = {int(p.place_id.rsplit("/", 1)[1]): p.phase for p in result.selected}
    assert phase[101] == "minimum" and phase[201] == "minimum" and phase[301] == "minimum"
    assert phase[102] == phase[103] == phase[202] == "target"
    assert phase[104] == "fill"


def test_category_maximum_is_never_exceeded() -> None:
    specs = [*BASE, *(Spec(100 + i, "museum", "0.9") for i in range(8))]

    result = run(specs)

    museum = next(c for c in result.by_category if c.category == "museum")
    assert museum.selected == 5  # max
    assert museum.status == "capped"
    assert {r.reason for r in result.rejected if r.category == "museum"} == {"category_full"}


def test_share_per_category_is_enforced_even_below_the_maximum() -> None:
    # Défense en profondeur : la validation impose max ≤ part maximale ; on force ici une part
    # plus faible (floor(0,2 × 10) = 2) sans passer par la validation.
    curation = small_curation()
    diversity = curation.diversity.model_copy(update={"max_share_per_category": Decimal("0.2")})
    curation = curation.model_copy(update={"diversity": diversity})
    assert curation.category_share_cap == 2
    specs = [*BASE, *(Spec(100 + i, "museum", "0.9") for i in range(6))]

    result = run(specs, curation=curation)

    museum = next(c for c in result.by_category if c.category == "museum")
    assert (museum.selected, museum.status) == (2, "below_target")  # statut le plus grave
    unmet = next(q for q in result.unmet_targets if q.category == "museum")
    assert unmet.reason == "category_full"  # objectif 3 > part maximale 2
    assert {r.reason for r in result.rejected if r.category == "museum"} == {"category_full"}


def test_food_group_cap_limits_restaurants_and_cafes_together() -> None:
    # Plafond food : floor(0,4 × 10) = 4, alors que restaurant (3) + cafe (2) permettraient 5.
    # Les lieux food sont les mieux classés ; l'objectif est atteint grâce aux autres catégories.
    specs = [
        *(Spec(101 + i, "museum", "0.1") for i in range(5)),
        *(Spec(201 + i, "monument", "0.1") for i in range(4)),
        *(Spec(300 + i, "restaurant", "0.9") for i in range(4)),
        *(Spec(400 + i, "cafe", "0.95") for i in range(3)),
    ]

    result = run(specs)

    assert result.food["selected"] == 4
    assert result.totals["selected"] == 10
    assert result.totals["removed_by_food_cap"] == 0
    food_rejected = [r for r in result.rejected if r.category in FOOD]
    assert {r.reason for r in food_rejected} <= {"food_cap", "category_full"}
    assert any(r.reason == "food_cap" for r in food_rejected)


def test_target_total_is_never_forced() -> None:
    # Trop peu de candidats : 3 lieux, objectif 10, minimum total 5.
    result = run([Spec(1, "museum", "0.5"), Spec(2, "monument", "0.5"), Spec(3, "museum", "0.4")])

    assert result.totals["selected"] == 3
    assert result.totals["target_reached"] is False
    assert "below_min_total" in result.alerts
    (quota,) = result.impossible_quotas
    assert (quota.category, quota.reason) == ("restaurant", "not_enough_candidates")


def test_target_reached_stops_the_selection() -> None:
    specs = [*BASE, *(Spec(100 + i, "museum", "0.9") for i in range(4)),
             *(Spec(200 + i, "monument", "0.8") for i in range(3)),
             *(Spec(300 + i, "restaurant", "0.7") for i in range(2)),
             Spec(400, "cafe", "0.95")]  # fmt: skip

    result = run(specs)

    assert result.totals["selected"] == 10
    assert result.totals["target_reached"] is True
    assert "target_reached" in {r.reason for r in result.rejected}


def test_category_below_minimum_is_reported() -> None:
    result = run([Spec(1, "museum", "0.5"), Spec(2, "restaurant", "0.5")])

    quota = next(q for q in result.impossible_quotas if q.category == "monument")
    assert quota.to_dict("min") == {
        "category": "monument",
        "min": 1,
        "selected": 0,
        "candidates_available": 0,
        "reason": "not_enough_candidates",
    }
    assert next(c for c in result.by_category if c.category == "monument").status == "below_min"


def test_unmet_target_is_reported_separately_from_minimums() -> None:
    result = run([*BASE])

    museum = next(q for q in result.unmet_targets if q.category == "museum")
    assert (museum.expected, museum.selected, museum.reason) == (3, 1, "not_enough_candidates")
    assert all(q.category != "museum" for q in result.impossible_quotas)


def test_final_food_control_can_push_a_category_below_its_minimum() -> None:
    # Total final 5 < objectif 10 : 4 lieux food sur 5 > 40 %. Les lieux food les moins bien
    # classés sont retirés jusqu'à food ≤ 0,4 × total ; restaurant passe sous son minimum.
    specs = [
        Spec(1, "museum", "0.5"),
        *(Spec(300 + i, "restaurant", f"0.{9 - i}") for i in range(3)),
        Spec(400, "cafe", "0.6"),
    ]

    result = run(specs)

    assert result.totals["removed_by_food_cap"] == 4
    assert result.food["selected"] == 0
    assert selected(result) == [1]
    assert rejected(result)[302] == ("removed_by_food_cap", ("removed_by_food_cap",))
    restaurant = next(q for q in result.impossible_quotas if q.category == "restaurant")
    assert restaurant.reason == "food_cap"
    assert "food_cap_below_min" in result.alerts
    assert (
        next(c for c in result.by_category if c.category == "restaurant").removed_by_food_cap == 3
    )


def test_food_removal_order_takes_the_worst_ranked_first() -> None:
    specs = [
        Spec(1, "museum", "0.5"),
        Spec(2, "monument", "0.5"),
        Spec(3, "museum", "0.4"),
        Spec(301, "restaurant", "0.9"),
        Spec(302, "restaurant", "0.8"),
        Spec(401, "cafe", "0.7"),
    ]

    result = run(specs)

    # 6 lieux, 3 food > 2,4 : retrait de 401 ; 5 lieux, 2 food ≤ 2 : arrêt.
    assert selected(result) == [1, 2, 3, 301, 302]
    assert rejected(result)[401][0] == "removed_by_food_cap"


# ---------------------------------------------------------------------------
# Décisions humaines
# ---------------------------------------------------------------------------


def test_excluded_place_is_never_selected_even_to_reach_a_minimum() -> None:
    specs = [*BASE, Spec(201, "monument", "0.99")]
    decisions = [
        {"action": "exclude", "place_id": pid(201), "reason": "fermé"},
        {"action": "exclude", "place_id": pid(902), "reason": "fermé aussi"},
    ]

    result = run(specs, decisions=decisions)

    assert 201 not in selected(result) and 902 not in selected(result)
    assert rejected(result)[201] == ("decision_excluded", ("decision_excluded",))
    assert next(q for q in result.impossible_quotas if q.category == "monument").reason == (
        "not_enough_candidates"
    )


def test_same_place_keeps_only_the_keep_place() -> None:
    specs = [
        *BASE,
        Spec(31, "monument", "0.9"),
        Spec(32, "museum", "0.3"),
        Spec(33, "museum", "0.4"),
    ]
    decisions = [
        {"action": "same_place", "keep": pid(32), "drop": [pid(31), pid(33)], "reason": "même lieu"}
    ]

    result = run(specs, pairs=[(31, 32)], decisions=decisions)

    assert 32 in selected(result)
    assert rejected(result)[31][0] == rejected(result)[33][0] == "decision_excluded"
    assert all(pid(31) not in c.members for c in result.components)  # groupe résolu en E5.5


def test_same_place_keep_must_still_be_eligible() -> None:
    specs = [*BASE, Spec(31, "monument", "0.9"), Spec(32, "museum", "0.3", eligible=False)]
    decisions = [{"action": "same_place", "keep": pid(32), "drop": [pid(31)], "reason": "même"}]

    result = run(specs, pairs=[(31, 32)], decisions=decisions)

    assert 32 not in selected(result) and 31 not in selected(result)
    assert rejected(result)[32] == ("not_eligible", ("not_eligible",))


def test_keep_separate_pair_resolved_in_e55_lets_both_places_in() -> None:
    specs = [*BASE, Spec(41, "museum", "0.9"), Spec(42, "museum", "0.8")]
    decisions = [{"action": "keep_separate", "members": [pid(41), pid(42)], "reason": "deux"}]

    result = run(specs, pairs=[(41, 42)], decisions=decisions)

    assert {41, 42} <= set(selected(result))
    assert result.components == ()


def test_not_relevant_place_is_never_selected() -> None:
    result = run([*BASE, Spec(201, "monument", "0.99", relevance="not_relevant")])

    assert rejected(result)[201] == ("not_relevant", ("not_relevant",))


# ---------------------------------------------------------------------------
# Motifs, statistiques, déterminisme
# ---------------------------------------------------------------------------


def test_reason_priority_with_several_failures() -> None:
    specs = [
        *BASE,
        Spec(201, "monument", "0.9", eligible=False, relevance="not_relevant"),
        Spec(202, "monument", "0.9", eligible=False),
    ]
    decisions = [{"action": "exclude", "place_id": pid(201), "reason": "fermé"}]

    result = run(specs, decisions=decisions)

    assert rejected(result)[201] == (
        "decision_excluded",
        ("decision_excluded", "not_eligible", "not_relevant"),
    )
    assert rejected(result)[202] == ("not_eligible", ("not_eligible",))
    assert REASON_PRIORITY[0] == "decision_excluded"


def test_quota_reasons_can_overlap() -> None:
    # Objectif atteint ET catégorie pleine : les deux motifs, category_full en premier.
    specs = [*BASE, *(Spec(100 + i, "museum", "0.9") for i in range(6)),
             *(Spec(200 + i, "monument", "0.8") for i in range(3)),
             Spec(400, "cafe", "0.85")]  # fmt: skip

    result = run(specs)

    assert result.totals["selected"] == 10
    reason, reasons = rejected(result)[105]
    assert reason == "category_full"
    assert reasons == ("category_full", "target_reached")


def test_statistics_are_consistent() -> None:
    specs = [
        *BASE,
        Spec(11, "restaurant", "0.6"),
        Spec(12, "restaurant", "0.5"),
        Spec(13, "restaurant", "0.4"),
        Spec(101, "museum", "0.9"),
        Spec(102, "museum", "0.3", eligible=False),
        Spec(201, "monument", "0.7", relevance="secondary"),
    ]
    result = run(specs, pairs=[(11, 12), (12, 13)])

    totals = result.totals
    assert totals["selected"] + len(result.rejected) == totals["input"] == len(specs)
    assert sum(c.selected for c in result.by_category) == totals["selected"]
    assert sum(c.candidates for c in result.by_category) == totals["candidates"]
    assert all(c.candidates == c.available + c.ambiguous_blocked for c in result.by_category)
    assert totals["ambiguous_blocked"] == 2
    assert [p.rank for p in result.selected] == list(range(1, totals["selected"] + 1))
    ranks = [p.rank_score for p in result.selected]
    assert ranks == sorted(ranks, reverse=True)
    museum_ranks = [p.rank_in_category for p in result.selected if p.category == "museum"]
    assert museum_ranks == list(range(1, len(museum_ranks) + 1))
    assert [item.place_id for item in result.review_list] == [pid(201)]


def test_counts_match_e55_curation_counts() -> None:
    specs = [*BASE, Spec(101, "museum", "0.3", eligible=False), Spec(201, "monument", "0.4")]
    decisions = [{"action": "exclude", "place_id": pid(201), "reason": "fermé"}]
    inputs = build_inputs(specs)
    loaded = CatalogueDecisions.model_validate({"version": 1, "decisions": decisions})
    results = apply_decisions(inputs, loaded)
    scores = [scores_of(s) for s in specs]
    relevance = [relevance_of(s) for s in specs]

    result = select_catalogue(inputs, scores, relevance, results, small_curation())
    expected, _ = curation_counts(inputs, scores, relevance, results)

    for key, value in expected.to_dict().items():
        assert result.totals[key] == value


def test_traceability_of_representatives_and_decisions() -> None:
    specs = [
        *BASE,
        Spec(11, "museum", "0.9"),
        Spec(12, "museum", "0.8"),
        Spec(13, "monument", "0.1"),
    ]
    decisions = [{"action": "exclude", "place_id": pid(13), "reason": "fermé définitivement"}]

    report = run(specs, pairs=[(11, 12)], decisions=decisions).report_dict()

    (component,) = report["components"]
    assert component["representatives"] == [pid(11)]
    assert report["exclusions"]["ambiguous_blocked"] == [
        {"place_id": pid(12), "component_id": component["component_id"], "kept": [pid(11)]}
    ]
    assert report["decisions"]["applied"][0]["reason"] == "fermé définitivement"
    assert [r["place_id"] for r in report["exclusions"]["by_decision"]] == [pid(13)]
    assert report["parameters"]["reason_priority"] == list(REASON_PRIORITY)
    assert report["parameters"]["group_caps"]["food"] == {
        "categories": ["cafe", "restaurant"],
        "max_share": 0.4,
        "cap": 4,
    }
    json.dumps(report, ensure_ascii=False)  # sérialisable


def test_result_is_identical_across_runs_and_input_orders() -> None:
    specs = [
        *BASE,
        *(Spec(100 + i, "museum", f"0.{5 + i % 4}") for i in range(7)),
        *(Spec(300 + i, "restaurant", "0.6") for i in range(4)),
        Spec(400, "cafe", "0.6"),
    ]
    pairs = [(100, 101), (300, 301)]
    first = run(specs, pairs=pairs).report_dict()
    second = run(list(reversed(specs)), pairs=list(reversed(pairs))).report_dict()

    assert json.dumps(first, sort_keys=True) == json.dumps(second, sort_keys=True)
    assert first == run(specs, pairs=pairs).report_dict()


def test_candidate_without_category_quota_is_an_error() -> None:
    with pytest.raises(SelectionError, match="sans quota"):
        run([*BASE, Spec(1, "garden_park", "0.5")])


def test_inputs_are_not_modified() -> None:
    specs = [*BASE, Spec(11, "museum", "0.9"), Spec(12, "museum", "0.8")]
    inputs = build_inputs(specs, [(11, 12)])
    before = json.dumps([(p.place, p.hours) for p in inputs.places], sort_keys=True)
    scores = [scores_of(s) for s in specs]
    loaded = CatalogueDecisions.model_validate({"version": 1, "decisions": []})

    select_catalogue(
        inputs,
        scores,
        [relevance_of(s) for s in specs],
        apply_decisions(inputs, loaded),
        small_curation(),
    )

    assert json.dumps([(p.place, p.hours) for p in inputs.places], sort_keys=True) == before
    assert [s.rank_score for s in scores] == [scores_of(s).rank_score for s in specs]
