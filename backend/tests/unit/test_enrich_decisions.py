"""E5.5 : décisions humaines de curation et groupes ambigus (docs/adr/006, D4)."""

from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any

import pytest

from etl.enrich.decisions import (
    CATALOGUE_DECISIONS_FILE,
    CatalogueDecisions,
    apply_decisions,
    catalogue_decisions_path,
    curation_counts,
    load_catalogue_decisions,
)
from etl.enrich.inputs import load_inputs
from etl.enrich.relevance import compute_relevance
from etl.enrich.schema import EnrichInputs
from etl.enrich.scoring import compute_scores
from etl.settings import DEFAULT_CONFIG_DIR, ConfigError, load_etl_config
from tests.unit.enrich_helpers import (
    clean_place,
    duplicates_document,
    group,
    hours_record,
    pid,
    places_document,
    ref,
    write_inputs,
)
from tests.unit.transform_helpers import default_config

# Jeu de test : reprend la forme des cas réels de la collecte 20261206T121825Z.
AZALAI = (11, 12, 13)  # triangle : trois groupes ambigus deux à deux
FALAFIL = (21, 22, 23)  # chaîne : 21-22 et 22-23
JEMAA_MONUMENT, JEMAA_SQUARE, JEMAA_SOUK = 31, 32, 33  # node, way, relation
PAIR = (41, 42)
GENERIC, PRIVATE = 51, 52  # non éligible (nom générique) ; not_relevant (access=private)

PLACES: dict[int, tuple[str, str]] = {
    11: ("restaurant", "node"),
    12: ("restaurant", "node"),
    13: ("restaurant", "node"),
    21: ("restaurant", "node"),
    22: ("restaurant", "node"),
    23: ("restaurant", "node"),
    31: ("monument", "node"),
    32: ("square_viewpoint", "way"),
    33: ("souk_craft", "relation"),
    41: ("cafe", "node"),
    42: ("restaurant", "node"),
    51: ("cafe", "node"),
    52: ("garden_park", "node"),
}


def p(osm_id: int) -> str:
    _, osm_type = PLACES[osm_id]
    return pid(osm_id, osm_type)


def r(osm_id: int) -> str:
    _, osm_type = PLACES[osm_id]
    return ref(osm_id, osm_type)


def documents() -> dict[str, dict[str, Any]]:
    clean, hours = [], []
    for osm_id, (category, osm_type) in PLACES.items():
        place = clean_place(osm_id, category=category, osm_type=osm_type)
        if osm_type != "node":
            place["coordinates"]["coord_source"] = f"{osm_type}_center"
            place["warnings"] = ["approx_center"]
        if osm_id == GENERIC:
            place["warnings"] = ["generic_name"]
        if osm_id == PRIVATE:
            place["tags"]["access"] = "private"
        if osm_id == JEMAA_MONUMENT:
            place["tags"]["historic"] = "memorial"
        clean.append(place)
        hours.append(hours_record(osm_id, category=category, osm_type=osm_type))
    pairs = [
        (11, 12),
        (11, 13),
        (12, 13),
        (21, 22),
        (22, 23),
        (JEMAA_MONUMENT, JEMAA_SQUARE),
        PAIR,
    ]
    ambiguous = [group("ambiguous", [r(a), r(b)]) for a, b in pairs]
    return {
        "clean_places": places_document(clean),
        "duplicates": duplicates_document(merged=[], ambiguous=ambiguous),
        "places_hours": places_document(hours),
    }


@pytest.fixture
def inputs(tmp_path: Path) -> EnrichInputs:
    write_inputs(tmp_path / "processed", documents())
    return load_inputs(tmp_path / "processed")


def decisions(*items: dict[str, Any]) -> CatalogueDecisions:
    return CatalogueDecisions.model_validate({"version": 1, "decisions": list(items)})


def same_place(keep: int, *drop: int, reason: str = "même lieu") -> dict[str, Any]:
    return {"action": "same_place", "keep": p(keep), "drop": [p(d) for d in drop], "reason": reason}


def exclude(osm_id: int, reason: str = "hors sujet") -> dict[str, Any]:
    return {"action": "exclude", "place_id": p(osm_id), "reason": reason}


def keep_separate(*members: int, reason: str = "deux lieux") -> dict[str, Any]:
    return {"action": "keep_separate", "members": [p(m) for m in members], "reason": reason}


JEMAA = same_place(JEMAA_SQUARE, JEMAA_MONUMENT, JEMAA_SOUK, reason="Jemaa el-Fna en trois objets")


# ---------------------------------------------------------------------------
# Chargement du fichier
# ---------------------------------------------------------------------------


def write(tmp_path: Path, text: str) -> Path:
    path = tmp_path / CATALOGUE_DECISIONS_FILE
    path.write_text(text, encoding="utf-8")
    return path


def test_shipped_file_contains_the_jemaa_el_fna_decision() -> None:
    loaded = load_catalogue_decisions(catalogue_decisions_path(DEFAULT_CONFIG_DIR))

    (decision,) = loaded.decisions
    assert decision.action == "same_place"
    assert decision.keep == "osm:way/1205420793"
    assert decision.drop == ("osm:node/3733264423", "osm:relation/7487205")
    assert "Jemaa el-Fna" in decision.reason


def test_missing_file_means_no_decision(tmp_path: Path) -> None:
    assert load_catalogue_decisions(tmp_path / "absent.yaml").decisions == ()


def test_null_decisions_means_no_decision(tmp_path: Path) -> None:
    assert load_catalogue_decisions(write(tmp_path, "version: 1\ndecisions:\n")).decisions == ()


def test_valid_decisions_are_loaded_with_sorted_identifiers(tmp_path: Path) -> None:
    path = write(
        tmp_path,
        "version: 1\ndecisions:\n"
        "  - {action: same_place, keep: 'osm:way/1', drop: ['osm:node/9', 'osm:node/2'],"
        " reason: même lieu}\n"
        "  - {action: exclude, place_id: 'osm:relation/3', reason: fermé}\n"
        "  - {action: keep_separate, members: ['osm:node/5', 'osm:node/4'], reason: distincts}\n",
    )

    same, excluded, separate = load_catalogue_decisions(path).decisions

    assert same.drop == ("osm:node/2", "osm:node/9")
    assert excluded.place_id == "osm:relation/3"
    assert separate.members == ("osm:node/4", "osm:node/5")


def _decision_file(*lines: str) -> str:
    return "version: 1\ndecisions:\n" + "".join(f"  - {line}\n" for line in lines)


SP = "{action: same_place, keep: 'osm:way/1', drop: ['osm:node/2'], reason: même lieu}"


@pytest.mark.parametrize(
    ("text", "fragment"),
    [
        pytest.param("version: 1\ndecisions: [", "YAML invalide", id="yaml-cassé"),
        pytest.param("- a\n- b\n", "dictionnaire", id="pas-un-dictionnaire"),
        pytest.param("version: 2\ndecisions: []\n", "version", id="version-inconnue"),
        pytest.param("decisions: []\n", "version", id="version-absente"),
        pytest.param(
            _decision_file("{action: delete, place_id: 'osm:node/1', reason: x}"),
            "action",
            id="action-inconnue",
        ),
        pytest.param(
            _decision_file("{action: exclude, place_id: 'osm:node/1', reason: x, by: moi}"),
            "by",
            id="champ-inconnu",
        ),
        pytest.param(
            "version: 1\ndecisions: []\nauthor: moi\n", "author", id="champ-inconnu-racine"
        ),
        pytest.param(
            _decision_file("{action: exclude, place_id: 'osm:node/1'}"),
            "reason",
            id="motif-absent",
        ),
        pytest.param(
            _decision_file("{action: exclude, place_id: 'osm:node/1', reason: ''}"),
            "motif vide",
            id="motif-vide",
        ),
        pytest.param(
            _decision_file("{action: exclude, place_id: 'osm:node/1', reason: '   '}"),
            "motif vide",
            id="motif-blanc",
        ),
        pytest.param(
            _decision_file("{action: exclude, place_id: 'node/1', reason: x}"),
            "identifiant invalide",
            id="identifiant-sans-préfixe",
        ),
        pytest.param(
            _decision_file("{action: exclude, place_id: 'osm:area/1', reason: x}"),
            "identifiant invalide",
            id="type-osm-inconnu",
        ),
        pytest.param(
            _decision_file("{action: exclude, place_id: 'osm:node/0', reason: x}"),
            "identifiant invalide",
            id="identifiant-nul",
        ),
        pytest.param(
            _decision_file("{action: exclude, reason: x}"), "place_id", id="exclude-sans-lieu"
        ),
        pytest.param(
            _decision_file("{action: same_place, keep: 'osm:way/1', drop: [], reason: x}"),
            "drop",
            id="same-place-sans-drop",
        ),
        pytest.param(
            _decision_file("{action: same_place, drop: ['osm:node/2'], reason: x}"),
            "keep",
            id="same-place-sans-keep",
        ),
        pytest.param(
            _decision_file(
                "{action: same_place, keep: 'osm:way/1', drop: ['osm:way/1'], reason: x}"
            ),
            "à la fois conservé",
            id="keep-dans-drop",
        ),
        pytest.param(
            _decision_file(
                "{action: same_place, keep: 'osm:way/1', drop: ['osm:node/2', 'osm:node/2'],"
                " reason: x}"
            ),
            "deux fois",
            id="drop-en-double",
        ),
        pytest.param(
            _decision_file("{action: keep_separate, members: ['osm:node/1'], reason: x}"),
            "members",
            id="keep-separate-un-membre",
        ),
        pytest.param(
            _decision_file(
                "{action: keep_separate, members: ['osm:node/1', 'osm:node/1'], reason: x}"
            ),
            "deux fois",
            id="keep-separate-membre-répété",
        ),
        pytest.param(
            _decision_file(SP, "{action: exclude, place_id: 'osm:node/2', reason: x}"),
            "plusieurs décisions",
            id="écarté-deux-fois",
        ),
        pytest.param(
            _decision_file(SP, "{action: exclude, place_id: 'osm:way/1', reason: x}"),
            "conservé (keep) et écarté",
            id="conservé-et-exclu",
        ),
        pytest.param(
            _decision_file(
                SP, "{action: keep_separate, members: ['osm:way/1', 'osm:node/2'], reason: x}"
            ),
            "identiques et distincts",
            id="même-lieu-et-distincts",
        ),
        pytest.param(
            _decision_file(
                "{action: keep_separate, members: ['osm:node/1', 'osm:node/2'], reason: x}",
                "{action: keep_separate, members: ['osm:node/2', 'osm:node/1'], reason: y}",
            ),
            "en double",
            id="keep-separate-en-double",
        ),
    ],
)
def test_invalid_file_is_a_blocking_error(tmp_path: Path, text: str, fragment: str) -> None:
    with pytest.raises(ConfigError) as exc_info:
        load_catalogue_decisions(write(tmp_path, text))

    report = "\n".join(exc_info.value.errors)
    assert CATALOGUE_DECISIONS_FILE in report
    assert fragment.lower() in report.lower()


def test_etl_config_does_not_depend_on_the_decisions_file(tmp_path: Path) -> None:
    # Les commandes E2 à E4 chargent la configuration sans lire catalogue_decisions.yaml.
    for name in ("pipeline.yaml", "categories.yaml", "curation.yaml"):
        (tmp_path / name).write_bytes((DEFAULT_CONFIG_DIR / name).read_bytes())
    write(tmp_path, "version: 1\ndecisions: [")

    assert load_etl_config(tmp_path).config_dir == tmp_path
    with pytest.raises(ConfigError):
        load_catalogue_decisions(catalogue_decisions_path(tmp_path))


# ---------------------------------------------------------------------------
# Application des décisions
# ---------------------------------------------------------------------------


def test_same_place_keeps_one_and_excludes_the_others_with_the_reason(
    inputs: EnrichInputs,
) -> None:
    results = apply_decisions(inputs, decisions(JEMAA))

    assert results.excluded_ids() == {p(JEMAA_MONUMENT), p(JEMAA_SOUK)}
    kept = results.get(p(JEMAA_SQUARE))
    assert not kept.excluded_by_decision
    assert [(d.role, d.reason) for d in kept.decisions] == [
        ("keep", "Jemaa el-Fna en trois objets")
    ]
    dropped = results.get(p(JEMAA_SOUK))
    assert [(d.action, d.role, d.decision_index) for d in dropped.decisions] == [
        ("same_place", "drop", 0)
    ]
    (outcome,) = results.outcomes
    assert outcome.status == "applied"
    assert outcome.place_ids == (p(JEMAA_SQUARE), p(JEMAA_MONUMENT), p(JEMAA_SOUK))


def test_exclude_requires_nothing_but_the_place_and_its_reason(inputs: EnrichInputs) -> None:
    results = apply_decisions(inputs, decisions(exclude(41, reason="fermé définitivement")))

    assert results.excluded_ids() == {p(41)}
    assert results.get(p(41)).to_dict()["decisions"] == [
        {
            "decision_index": 0,
            "action": "exclude",
            "role": "exclude",
            "reason": "fermé définitivement",
        }
    ]


def test_decision_with_a_missing_place_is_not_applied_at_all(inputs: EnrichInputs) -> None:
    absent = "osm:node/999"
    loaded = decisions(
        {"action": "same_place", "keep": p(32), "drop": [p(31), absent], "reason": "même lieu"},
        exclude(41),
    )

    results = apply_decisions(inputs, loaded)

    assert results.excluded_ids() == {p(41)}  # la décision partielle n'écarte pas node/31
    assert results.get(p(31)).decisions == ()
    assert results.get(p(32)).decisions == ()
    report = results.decisions_report()
    assert [o["index"] for o in report["applied"]] == [1]
    (unmatched,) = report["unmatched"]
    assert unmatched["status"] == "unmatched"
    assert unmatched["missing"] == [absent]
    (warning,) = results.warnings
    assert warning.code == "decision_unmatched"
    assert absent in warning.message
    # Le groupe ambigu 31-32 n'est donc pas résolu.
    assert results.get(p(31)).ambiguity.resolution == "unresolved"


def test_no_author_or_date_is_invented(inputs: EnrichInputs) -> None:
    results = apply_decisions(inputs, decisions(exclude(41)))

    dumped = json.dumps(
        [results.get(p(41)).to_dict(), results.decisions_report()], ensure_ascii=False
    )
    for invented in ("author", "decided_by", "decided_at", "date"):
        assert invented not in dumped


# ---------------------------------------------------------------------------
# Groupes ambigus et composantes connexes
# ---------------------------------------------------------------------------


def _component_of(results: Any, osm_id: int) -> Any:
    component_id = results.get(p(osm_id)).ambiguity.component_id
    return next(c for c in results.components if c.component_id == component_id)


def test_azalai_triangle_forms_a_single_component(inputs: EnrichInputs) -> None:
    results = apply_decisions(inputs, decisions())

    component = _component_of(results, 11)
    assert component.members == tuple(sorted(p(i) for i in AZALAI))
    assert len(component.group_ids) == 3
    assert component.separated == ()
    assert {results.get(p(i)).ambiguity.component_id for i in AZALAI} == {component.component_id}


def test_falafil_chain_forms_a_single_component(inputs: EnrichInputs) -> None:
    # 21 et 23 ne sont pas directement ambigus, mais 22 les relie : une seule composante.
    results = apply_decisions(inputs, decisions())

    component = _component_of(results, 21)
    assert component.members == tuple(sorted(p(i) for i in FALAFIL))
    assert len(component.group_ids) == 2
    assert results.get(p(23)).ambiguity.component_id == component.component_id


def test_unresolved_groups_are_kept_and_no_place_is_removed(inputs: EnrichInputs) -> None:
    results = apply_decisions(inputs, decisions())

    assert results.excluded_ids() == frozenset()
    assert len(results.places) == len(inputs.places)
    assert {g.resolution for g in results.groups} == {"unresolved"}
    assert sorted(len(c.members) for c in results.components) == [2, 2, 3, 3]
    assert results.get(p(51)).ambiguity.to_dict() == {
        "group_ids": [],
        "component_id": None,
        "resolution": "none",
    }


def test_same_place_resolves_its_ambiguous_group(inputs: EnrichInputs) -> None:
    results = apply_decisions(inputs, decisions(JEMAA))

    jemaa_group = next(g for g in results.groups if p(JEMAA_MONUMENT) in g.members)
    assert (jemaa_group.resolution, jemaa_group.decision_index) == ("same_place", 0)
    assert jemaa_group.component_id is None
    assert results.get(p(JEMAA_SQUARE)).ambiguity.resolution == "resolved_by_decision"
    assert results.get(p(JEMAA_SOUK)).ambiguity.resolution == "none"
    assert all(p(JEMAA_MONUMENT) not in c.members for c in results.components)


def test_keep_separate_on_a_pair_resolves_the_group(inputs: EnrichInputs) -> None:
    results = apply_decisions(inputs, decisions(keep_separate(*PAIR)))

    pair_group = next(g for g in results.groups if p(41) in g.members)
    assert (pair_group.resolution, pair_group.decision_index) == ("keep_separate", 0)
    assert results.get(p(41)).ambiguity.component_id is None
    assert results.excluded_ids() == frozenset()  # keep_separate n'exclut personne
    assert [d.role for d in results.get(p(42)).decisions] == ["keep_separate"]


def test_keep_separate_inside_a_triangle_cuts_only_its_link(inputs: EnrichInputs) -> None:
    # 11 et 12 sont distincts, mais 13 reste ambigu avec chacun : la composante subsiste,
    # et E5.6 sait que 11 et 12 peuvent être retenus ensemble.
    results = apply_decisions(inputs, decisions(keep_separate(11, 12)))

    component = _component_of(results, 13)
    assert component.members == tuple(sorted(p(i) for i in AZALAI))
    assert len(component.group_ids) == 2
    assert component.separated == ((p(11), p(12)),)
    cut = next(g for g in results.groups if set(g.members) == {p(11), p(12)})
    assert cut.resolution == "keep_separate"


def test_keep_separate_in_the_middle_of_a_chain_splits_it(inputs: EnrichInputs) -> None:
    results = apply_decisions(inputs, decisions(keep_separate(21, 22), keep_separate(22, 23)))

    assert all(results.get(p(i)).ambiguity.component_id is None for i in FALAFIL)
    assert all(results.get(p(i)).ambiguity.resolution == "resolved_by_decision" for i in FALAFIL)


def test_keep_separate_without_ambiguous_group_is_applied_with_a_warning(
    inputs: EnrichInputs,
) -> None:
    results = apply_decisions(inputs, decisions(keep_separate(51, 52)))

    assert results.outcomes[0].status == "applied"
    (warning,) = results.warnings
    assert warning.code == "keep_separate_without_group"


# ---------------------------------------------------------------------------
# Indépendance vis-à-vis des scores et de la pertinence (E5.4)
# ---------------------------------------------------------------------------


def test_excluded_place_keeps_its_relevance_scores_and_data(inputs: EnrichInputs) -> None:
    curation = default_config().curation
    before_places = copy.deepcopy([(x.place, x.hours) for x in inputs.places])
    scores_before = compute_scores(inputs, curation)
    relevance_before = compute_relevance(inputs)

    results = apply_decisions(inputs, decisions(JEMAA))

    assert p(JEMAA_MONUMENT) in results.excluded_ids()
    relevance = {x.place_id: x for x in compute_relevance(inputs)}
    assert relevance[p(JEMAA_MONUMENT)].value == "primary"  # inchangée malgré l'exclusion
    assert compute_scores(inputs, curation) == scores_before
    assert compute_relevance(inputs) == relevance_before
    assert [(x.place, x.hours) for x in inputs.places] == before_places


def test_results_are_deterministic_and_ordered(inputs: EnrichInputs) -> None:
    loaded = decisions(exclude(41), JEMAA, keep_separate(11, 12))

    first = apply_decisions(inputs, loaded)
    second = apply_decisions(inputs, loaded)

    assert first == second
    assert tuple(x.place_id for x in first.places) == inputs.place_ids()
    assert [o.index for o in first.outcomes] == [0, 1, 2]
    assert [g.group_id for g in first.groups] == [g.group_id for g in inputs.ambiguous_groups]
    assert list(first.components) == sorted(first.components, key=lambda c: c.members)
    dump = json.dumps([x.to_dict() for x in first.places], sort_keys=True)
    assert dump == json.dumps([x.to_dict() for x in second.places], sort_keys=True)


# ---------------------------------------------------------------------------
# Compteurs
# ---------------------------------------------------------------------------


def test_counts_are_distinct_and_candidates_are_not_a_naive_subtraction(
    inputs: EnrichInputs,
) -> None:
    # 51 : non éligible ET exclu ; 52 : not_relevant ET exclu ; 31, 33 : exclus (Jemaa).
    curation = default_config().curation
    scores = compute_scores(inputs, curation)
    relevance = compute_relevance(inputs)
    results = apply_decisions(inputs, decisions(JEMAA, exclude(GENERIC), exclude(PRIVATE)))

    totals, by_category = curation_counts(inputs, scores, relevance, results)

    assert totals.to_dict() == {
        "input": 13,
        "eligible": 12,
        "ineligible": 1,
        "not_relevant": 1,
        "excluded_by_decision": 4,
        "candidates": 9,  # 13 - 4 lieux écartés ; pas 13 - (1 + 1 + 4) = 7
    }
    assert by_category["cafe"].to_dict() == {
        "input": 2,
        "eligible": 1,
        "ineligible": 1,
        "not_relevant": 0,
        "excluded_by_decision": 1,
        "candidates": 1,
    }
    assert sum(c.candidates for c in by_category.values()) == totals.candidates
    assert list(by_category) == sorted(by_category)


def test_counts_require_scores_and_relevance_for_every_place(inputs: EnrichInputs) -> None:
    scores = compute_scores(inputs, default_config().curation)
    results = apply_decisions(inputs, decisions())

    with pytest.raises(ValueError, match="exactement"):
        curation_counts(inputs, scores[1:], compute_relevance(inputs), results)
