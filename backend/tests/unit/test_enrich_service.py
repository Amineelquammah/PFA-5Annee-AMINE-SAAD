"""E5.7 : construction des fichiers de sortie (etl/enrich/service.py, sans orchestration).

Les entrées sont de fausses sorties E3/E4 écrites dans tmp_path puis traitées par les vraies
fonctions E5.1 à E5.6 : les tests vérifient l'assemblage, jamais un recalcul.
"""

from __future__ import annotations

import copy
import dataclasses
import errno
import hashlib
import json
import os
import shutil
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest

from etl.enrich import service
from etl.enrich.decisions import CatalogueDecisions, DecisionWarning, apply_decisions
from etl.enrich.hours import EnrichHoursError, compute_hours
from etl.enrich.inputs import EnrichInputError, load_inputs
from etl.enrich.publish import PublishError
from etl.enrich.relevance import compute_relevance
from etl.enrich.scoring import compute_scores, scoring_parameters
from etl.enrich.selection import SelectionError, select_catalogue
from etl.enrich.service import (
    E3_FIELDS,
    ConfigDigests,
    EnrichComputation,
    EnrichDocuments,
    EnrichError,
    EnrichOutputError,
    build_documents,
    catalogue_document,
    config_digests,
    coordinates_precision,
    count_by,
    distributions,
    enriched_record,
    enriched_records,
    median,
    numeric_summary,
    places_enriched_document,
    relevance_counts,
    run_enrich,
    selection_report_document,
    warnings_summary,
)
from etl.enrich.values import compute_values
from etl.settings import DEFAULT_CONFIG_DIR, ConfigError, load_etl_config
from tests.unit.enrich_helpers import (
    OSM_AS_OF,
    RUN_ID,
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

CONFIG = ConfigDigests("a" * 64, "b" * 64, "c" * 64)


def osm_attribute(tag: str, raw: str, osm_id: int, category: str) -> dict[str, Any]:
    """Attribut présent au format de clean/places.json (E3)."""
    return {
        "tag": tag,
        "value": raw,
        "raw": raw,
        "status": "present",
        "provenance": {
            "origin": "osm",
            "source": pid(osm_id),
            "collections": [
                {
                    "batch": category,
                    "retrieved_at": "2026-12-06T12:19:07+00:00",
                    "osm_data_as_of": OSM_AS_OF,
                }
            ],
        },
        "alternatives": [],
    }


def sample_inputs(run_id: str = RUN_ID) -> dict[str, dict[str, Any]]:
    """6 lieux : 2 musées (dont un avec horaires et wikidata), un restaurant en way avec
    avertissement E3, un café en relation, un monument et un restaurant ambigus entre eux."""
    museum = clean_place(1, category="museum")
    museum["name"] = {"display": "Musée", "display_source": "name", "original": "Musée",
                      "variants": {"name": "Musée", "name:ar": "متحف"}}  # fmt: skip
    museum["attributes"] = {
        "opening_hours": osm_attribute("opening_hours", "Mo-Su 09:00-18:00", 1, "museum"),
        "wikidata": osm_attribute("wikidata", "Q1", 1, "museum"),
    }
    museum["tags"] = {"name": "Musée", "tourism": "museum", "wikidata": "Q1"}
    museum["coordinates"]["source"] = pid(1)

    restaurant = clean_place(3, category="restaurant", osm_type="way")
    restaurant["coordinates"]["coord_source"] = "way_center"
    restaurant["warnings"] = ["approx_center"]
    cafe = clean_place(4, category="cafe", osm_type="relation")
    cafe["coordinates"]["coord_source"] = "relation_center"

    places = [
        museum,
        clean_place(2, category="museum"),
        restaurant,
        cafe,
        clean_place(5, category="monument"),
        clean_place(6, category="restaurant"),
    ]
    hours = [
        hours_record(1, category="museum", parse_status="parsed", raw="Mo-Su 09:00-18:00"),
        hours_record(2, category="museum"),
        hours_record(3, category="restaurant", osm_type="way"),
        hours_record(4, category="cafe", osm_type="relation"),
        hours_record(5, category="monument"),
        hours_record(6, category="restaurant"),
    ]
    hours[0]["source_attribute"] = {
        "tag": "opening_hours",
        "status": "present",
        "provenance": museum["attributes"]["opening_hours"]["provenance"],
        "alternatives": [],
    }
    return {
        "clean_places": places_document(places, run_id),
        "duplicates": duplicates_document(
            merged=[], ambiguous=[group("ambiguous", [ref(5), ref(6)])], run_id=run_id
        ),
        "places_hours": places_document(hours, run_id),
    }


def build(
    tmp_path: Path,
    documents: dict[str, dict[str, Any]] | None = None,
    decisions: list[dict[str, Any]] | None = None,
    config: ConfigDigests = CONFIG,
) -> EnrichComputation:
    write_inputs(tmp_path, documents or sample_inputs())
    etl_config = default_config()
    inputs = load_inputs(tmp_path)
    scores = compute_scores(inputs, etl_config.curation)
    relevance = compute_relevance(inputs)
    results = apply_decisions(
        inputs, CatalogueDecisions.model_validate({"version": 1, "decisions": decisions or []})
    )
    return EnrichComputation(
        inputs=inputs,
        values=compute_values(inputs, etl_config.categories),
        hours=compute_hours(inputs, etl_config.categories),
        scores=scores,
        relevance=relevance,
        decisions=results,
        selection=select_catalogue(inputs, scores, relevance, results, etl_config.curation),
        curation=etl_config.curation,
        config=config,
    )


@pytest.fixture
def computation(tmp_path: Path) -> EnrichComputation:
    return build(tmp_path)


def by_id(records: Any) -> dict[str, dict[str, Any]]:
    return {r["place_id"]: r for r in records}


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


# ---------------------------------------------------------------------------
# Enregistrement enrichi
# ---------------------------------------------------------------------------


def test_record_contract(computation: EnrichComputation) -> None:
    record = enriched_records(computation)[0]

    assert list(record) == [
        *E3_FIELDS,
        "merged_group_id",
        "values",
        "scores",
        "eligibility",
        "tourism_relevance",
        "ambiguity",
        "decisions",
        "excluded_by_decision",
        "warnings",
    ]
    assert list(record["values"]) == [
        "cost_mad",
        "visit_duration_min",
        "opening_hours",
        "assumed_opening_hours",
    ]
    assert list(record["warnings"]) == ["clean", "values", "hours"]
    for absent in ("provenance", "selection"):
        assert absent not in record
    assert "scripts" not in record["name"]


def test_e3_fields_are_copied_faithfully(computation: EnrichComputation) -> None:
    for place, record in zip(computation.inputs.places, enriched_records(computation), strict=True):
        for key in E3_FIELDS:
            if key == "coordinates":
                expected = {**place.place[key], "precision": record[key]["precision"]}
                assert record[key] == expected
            else:
                assert record[key] == place.place[key]
        assert record["warnings"]["clean"] == place.place["warnings"]


def test_name_keeps_the_real_e3_structure(computation: EnrichComputation) -> None:
    museum = by_id(enriched_records(computation))[pid(1)]

    assert museum["name"] == {
        "display": "Musée",
        "display_source": "name",
        "original": "Musée",
        "variants": {"name": "Musée", "name:ar": "متحف"},
    }


def test_e4_hours_are_copied_inside_e53_provenance(computation: EnrichComputation) -> None:
    for place, record in zip(computation.inputs.places, enriched_records(computation), strict=True):
        observed = record["values"]["opening_hours"]
        assert observed["record"] == place.hours["opening_hours"]
    museum = by_id(enriched_records(computation))[pid(1)]
    assert museum["values"]["opening_hours"]["origin"] == "osm"
    assert museum["values"]["assumed_opening_hours"]["status"] == "missing"


def test_copies_do_not_share_state_with_inputs(computation: EnrichComputation) -> None:
    before = copy.deepcopy([dict(p.place) for p in computation.inputs.places])
    records = enriched_records(computation)

    records[0]["coordinates"]["lat"] = 0
    records[0]["tags"]["name"] = "modifié"
    records[0]["warnings"]["clean"].append("x")

    assert [dict(p.place) for p in computation.inputs.places] == before
    assert "precision" not in computation.inputs.places[0].place["coordinates"]


@pytest.mark.parametrize(
    ("coord_source", "precision"),
    [("node", "exact"), ("way_center", "approx_center"), ("relation_center", "approx_center")],
)
def test_coordinates_precision(coord_source: str, precision: str) -> None:
    assert coordinates_precision(coord_source) == precision


@pytest.mark.parametrize("coord_source", [None, "way", "centroid"])
def test_unknown_coord_source_is_an_error(coord_source: Any) -> None:
    with pytest.raises(EnrichOutputError, match="coord_source inconnu"):
        coordinates_precision(coord_source)


def test_precision_of_each_place(computation: EnrichComputation) -> None:
    records = by_id(enriched_records(computation))

    assert records[pid(1)]["coordinates"]["precision"] == "exact"
    assert records[pid(3, "way")]["coordinates"]["precision"] == "approx_center"
    assert records[pid(4, "relation")]["coordinates"]["precision"] == "approx_center"


def test_computed_blocks_come_from_e5_results(computation: EnrichComputation) -> None:
    for row, record in zip(computation.rows(), enriched_records(computation), strict=True):
        place, values, hours, scores, relevance, curation = row
        assert record["merged_group_id"] == place.merged_group_id
        assert record["values"]["cost_mad"] == values.cost_mad.to_dict()
        assert record["values"]["visit_duration_min"] == values.visit_duration_min.to_dict()
        assert record["values"]["assumed_opening_hours"] == hours.assumed_opening_hours.to_dict()
        assert record["scores"] == scores.scores_dict()
        assert record["eligibility"] == scores.eligibility.to_dict()
        assert record["tourism_relevance"] == relevance.to_dict()
        assert record["ambiguity"] == curation.to_dict()["ambiguity"]
        assert record["decisions"] == curation.to_dict()["decisions"]
        assert record["excluded_by_decision"] == curation.excluded_by_decision
        assert record["warnings"]["values"] == [w.to_dict() for w in values.warnings]
        assert record["warnings"]["hours"] == [w.to_dict() for w in hours.warnings]


def test_missing_optional_e3_fields_stay_absent(tmp_path: Path) -> None:
    documents = sample_inputs()
    for place in documents["clean_places"]["places"]:
        del place["tag_origins"], place["name_alternatives"]

    records = enriched_records(build(tmp_path, documents))

    assert all("tag_origins" not in r and "name_alternatives" not in r for r in records)


def test_missing_coord_source_is_an_error(computation: EnrichComputation) -> None:
    place = computation.inputs.places[0]
    broken = dataclasses.replace(
        place, place={**place.place, "coordinates": {"lat": 31.6, "lon": -7.9}}
    )
    row = list(next(iter(computation.rows())))
    row[0] = broken

    with pytest.raises(EnrichOutputError, match=f"{place.place_id} : coord_source inconnu"):
        enriched_record(*row)


def test_record_refuses_results_of_another_place(computation: EnrichComputation) -> None:
    rows = list(computation.rows())
    mixed = list(rows[0])
    mixed[3] = rows[1][3]  # scores d'un autre lieu

    with pytest.raises(EnrichOutputError, match="résultats E5 d'autres lieux"):
        enriched_record(*mixed)


def test_computation_refuses_misaligned_results(computation: EnrichComputation) -> None:
    with pytest.raises(EnrichOutputError, match="scores"):
        dataclasses.replace(computation, scores=tuple(reversed(computation.scores)))


def test_computation_refuses_another_run(computation: EnrichComputation) -> None:
    selection = dataclasses.replace(computation.selection, run_id="20990101T000000Z")

    with pytest.raises(EnrichOutputError, match="collecte"):
        dataclasses.replace(computation, selection=selection)


# ---------------------------------------------------------------------------
# places_enriched.json et catalogue.json
# ---------------------------------------------------------------------------


def test_places_enriched_document(computation: EnrichComputation) -> None:
    records = enriched_records(computation)
    document = places_enriched_document(computation, records)
    files = {f.role: f.sha256 for f in computation.inputs.files}

    assert list(document) == ["format_version", "run_id", "inputs", "scoring", "count", "places"]
    assert document["format_version"] == 1 and document["run_id"] == RUN_ID
    assert document["inputs"] == {
        "clean_sha256": files["clean_places"],
        "duplicates_sha256": files["duplicates"],
        "hours_sha256": files["places_hours"],
        "categories_sha256": "a" * 64,
        "curation_sha256": "b" * 64,
        "decisions_sha256": "c" * 64,
    }
    assert document["scoring"] == scoring_parameters(computation.curation)
    assert document["count"] == 6
    assert [p["place_id"] for p in document["places"]] == list(computation.inputs.place_ids())


def test_catalogue_contains_exactly_the_selection(computation: EnrichComputation) -> None:
    records = enriched_records(computation)
    document = catalogue_document(computation, records, "e" * 64)
    selection = computation.selection

    assert list(document) == ["format_version", "run_id", "inputs", "count", "places"]
    assert document["inputs"] == {
        "enriched_sha256": "e" * 64,
        "curation_sha256": "b" * 64,
        "decisions_sha256": "c" * 64,
    }
    assert tuple(p["place_id"] for p in document["places"]) == selection.selected_ids()
    assert document["count"] == len(selection.selected) == selection.totals["selected"]
    for place, selected in zip(document["places"], selection.selected, strict=True):
        assert place["selection"] == {
            "rank": selected.rank,
            "rank_in_category": selected.rank_in_category,
            "phase": selected.phase,
        }
        assert {k: v for k, v in place.items() if k != "selection"} == by_id(records)[
            selected.place_id
        ]
    assert all("selection" not in r for r in records)  # les enregistrements ne sont pas modifiés


def test_ambiguous_member_is_blocked_and_not_in_catalogue(computation: EnrichComputation) -> None:
    blocked = {b.place_id for c in computation.selection.components for b in c.blocked}
    document = catalogue_document(computation, enriched_records(computation), "e" * 64)

    assert len(blocked) == 1
    assert blocked.isdisjoint(p["place_id"] for p in document["places"])


# ---------------------------------------------------------------------------
# Distributions
# ---------------------------------------------------------------------------


def test_median_odd_and_even() -> None:
    assert median([Decimal("0.3"), Decimal("0.1"), Decimal("0.2")]) == Decimal("0.2")
    assert median([Decimal("0.4"), Decimal("0.1"), Decimal("0.2"), Decimal("0.3")]) == Decimal(
        "0.25"
    )
    # Moyenne des deux valeurs centrales, arrondie à 6 décimales (ROUND_HALF_UP).
    assert median([Decimal("0.000001"), Decimal("0.000002")]) == Decimal("0.000002")
    assert median([Decimal("0.5")]) == Decimal("0.5")


def test_median_of_empty_set_is_refused() -> None:
    with pytest.raises(ValueError):
        median([])


def test_numeric_summary() -> None:
    assert numeric_summary([Decimal("0.5"), Decimal("0.25"), Decimal("1")]) == {
        "count": 3,
        "min": 0.25,
        "max": 1,
        "median": 0.5,
    }
    assert numeric_summary([]) == {"count": 0, "min": None, "max": None, "median": None}


def test_count_by_sorts_keys() -> None:
    assert list(count_by(["osm", "estimated", "osm", "missing"]).items()) == [
        ("estimated", 1),
        ("missing", 1),
        ("osm", 2),
    ]


def test_distributions_of_all_and_selected_places(computation: EnrichComputation) -> None:
    result = distributions(computation)
    selected = set(computation.selection.selected_ids())

    assert list(result) == ["all", "selected"]
    assert list(result["all"]) == [
        "quality",
        "rank_score",
        "osm_notoriety_proxy",
        "hours_status",
        "cost_origin",
        "duration_origin",
    ]
    qualities = sorted(s.quality for s in computation.scores)
    assert result["all"]["quality"]["count"] == 6
    assert result["all"]["quality"]["median"] == float((qualities[2] + qualities[3]) / 2)
    assert result["all"]["hours_status"] == {"osm_parsed": 1, "unknown": 5}
    assert sum(result["all"]["cost_origin"].values()) == 6
    assert result["all"]["duration_origin"] == {"estimated": 6}
    assert result["selected"]["quality"]["count"] == len(selected)
    assert sum(result["selected"]["hours_status"].values()) == len(selected)


def test_distributions_with_empty_selection(computation: EnrichComputation) -> None:
    selection = dataclasses.replace(computation.selection, selected=())
    result = distributions(dataclasses.replace(computation, selection=selection))

    assert result["selected"]["rank_score"] == {
        "count": 0,
        "min": None,
        "max": None,
        "median": None,
    }
    assert result["selected"]["cost_origin"] == {}


# ---------------------------------------------------------------------------
# Avertissements et rapport
# ---------------------------------------------------------------------------


def test_place_warnings_are_counted_by_code(computation: EnrichComputation) -> None:
    summary = warnings_summary(computation)

    assert summary["places"]["clean"] == {"approx_center": 1}
    expected_values = count_by(w.code for v in computation.values for w in v.warnings)
    expected_hours = count_by(w.code for h in computation.hours for w in h.warnings)
    assert summary["places"]["values"] == expected_values
    assert summary["places"]["hours"] == expected_hours
    assert summary["global"] == {"decisions": {"by_code": {}, "items": []}}


def test_global_decision_warnings_are_reported(computation: EnrichComputation) -> None:
    warnings = (
        DecisionWarning("unmatched", "décision 0 sans lieu"),
        DecisionWarning("unmatched", "décision 2 sans lieu"),
    )
    decisions = dataclasses.replace(computation.decisions, warnings=warnings)

    summary = warnings_summary(dataclasses.replace(computation, decisions=decisions))

    assert summary["global"]["decisions"] == {
        "by_code": {"unmatched": 2},
        "items": [w.to_dict() for w in warnings],
    }


def test_malformed_e3_warning_is_an_error(tmp_path: Path) -> None:
    documents = sample_inputs()
    documents["clean_places"]["places"][1]["warnings"] = [{"code": "x"}]
    computation = build(tmp_path, documents)

    with pytest.raises(EnrichOutputError, match="avertissement E3"):
        warnings_summary(computation)


def test_relevance_counts_always_list_the_four_values(computation: EnrichComputation) -> None:
    counts = relevance_counts(computation)

    assert list(counts) == ["primary", "secondary", "service", "not_relevant"]
    assert sum(counts.values()) == 6


def test_selection_report_document(computation: EnrichComputation) -> None:
    document = selection_report_document(computation, "e" * 64, "f" * 64)
    report = computation.selection.report_dict()

    assert list(document) == [
        "format_version",
        "run_id",
        "inputs",
        "parameters",
        "totals",
        "by_category",
        "groups",
        "tourism_relevance",
        "impossible_quotas",
        "unmet_targets",
        "alerts",
        "components",
        "exclusions",
        "rejected",
        "review_list",
        "decisions",
        "distributions",
        "warnings",
    ]
    assert document["inputs"] == {
        "enriched_sha256": "e" * 64,
        "catalogue_sha256": "f" * 64,
        "curation_sha256": "b" * 64,
        "decisions_sha256": "c" * 64,
    }
    for key, value in report.items():
        assert document[key] == value  # report_dict repris sans modification
    assert document["distributions"] == distributions(computation)
    assert document["warnings"] == warnings_summary(computation)


# ---------------------------------------------------------------------------
# Sérialisation, empreintes, déterminisme
# ---------------------------------------------------------------------------


def test_documents_are_chained_by_sha256(computation: EnrichComputation) -> None:
    documents = build_documents(computation)
    catalogue = json.loads(documents.catalogue)
    report = json.loads(documents.selection_report)

    assert catalogue["inputs"]["enriched_sha256"] == sha(documents.places_enriched)
    assert report["inputs"]["enriched_sha256"] == sha(documents.places_enriched)
    assert report["inputs"]["catalogue_sha256"] == sha(documents.catalogue)
    assert documents.places_enriched_sha256 == sha(documents.places_enriched)
    assert documents.catalogue_sha256 == sha(documents.catalogue)
    assert documents.selection_report_sha256 == sha(documents.selection_report)
    assert list(documents.files()) == [
        "places_enriched.json",
        "catalogue.json",
        "selection_report.json",
    ]


def test_three_documents_are_consistent(computation: EnrichComputation) -> None:
    documents = build_documents(computation)
    enriched = json.loads(documents.places_enriched)
    catalogue = json.loads(documents.catalogue)
    report = json.loads(documents.selection_report)

    records = by_id(enriched["places"])
    assert catalogue["count"] == report["totals"]["selected"] == len(catalogue["places"])
    assert enriched["count"] == report["totals"]["input"] == len(enriched["places"])
    for place in catalogue["places"]:
        assert {k: v for k, v in place.items() if k != "selection"} == records[place["place_id"]]
    assert [p["place_id"] for p in catalogue["places"]] == list(
        computation.selection.selected_ids()
    )


def test_serialization_uses_project_json_format(computation: EnrichComputation) -> None:
    documents = build_documents(computation)

    for data in documents.files().values():
        assert data.endswith(b"}\n")
        assert data.startswith(b'{\n  "format_version": 1,')
    assert "متحف".encode() in documents.places_enriched  # ensure_ascii=False


def test_documents_are_deterministic(tmp_path: Path) -> None:
    first = build_documents(build(tmp_path / "a"))
    second = build_documents(build(tmp_path / "b"))

    assert first == second


def test_input_order_does_not_change_records_or_catalogue(tmp_path: Path) -> None:
    documents = sample_inputs()
    shuffled = copy.deepcopy(documents)
    shuffled["clean_places"]["places"].reverse()
    shuffled["places_hours"]["places"].reverse()

    first = build_documents(build(tmp_path / "a", documents))
    second = build_documents(build(tmp_path / "b", shuffled))

    # Les fichiers d'entrée diffèrent (ordre), donc leurs empreintes aussi ; pas les lieux.
    a, b = json.loads(first.places_enriched), json.loads(second.places_enriched)
    assert a["places"] == b["places"]
    assert json.loads(first.catalogue)["places"] == json.loads(second.catalogue)["places"]


def test_absent_decisions_file_gives_null_digest(tmp_path: Path) -> None:
    computation = build(tmp_path, config=ConfigDigests("a" * 64, "b" * 64, None))
    documents = build_documents(computation)

    for data in documents.files().values():
        assert json.loads(data)["inputs"]["decisions_sha256"] is None


def test_config_digests(tmp_path: Path) -> None:
    (tmp_path / "categories.yaml").write_bytes(b"categories: []\n")
    (tmp_path / "curation.yaml").write_bytes(b"version: 1\n")

    without = config_digests(tmp_path)
    (tmp_path / "catalogue_decisions.yaml").write_bytes(b"version: 1\n")
    with_decisions = config_digests(tmp_path)

    assert without == ConfigDigests(sha(b"categories: []\n"), sha(b"version: 1\n"), None)
    assert with_decisions.decisions_sha256 == sha(b"version: 1\n")


def test_decision_exclusion_is_traced_in_records(tmp_path: Path) -> None:
    decisions = [{"action": "exclude", "place_id": pid(2), "reason": "fermé définitivement"}]
    computation = build(tmp_path, decisions=decisions)
    records = by_id(enriched_records(computation))

    assert records[pid(2)]["excluded_by_decision"] is True
    assert records[pid(2)]["decisions"] == [
        {
            "decision_index": 0,
            "action": "exclude",
            "role": "exclude",
            "reason": "fermé définitivement",
        }
    ]
    catalogue = catalogue_document(computation, tuple(records.values()), "e" * 64)
    assert pid(2) not in [p["place_id"] for p in catalogue["places"]]


# ---------------------------------------------------------------------------
# Orchestration : run_enrich
# ---------------------------------------------------------------------------

LATER_RUN = "20261207T080000Z"
BUSINESS_STEPS = (
    "load_catalogue_decisions",
    "load_inputs",
    "compute_values",
    "compute_hours",
    "compute_scores",
    "compute_relevance",
    "apply_decisions",
    "select_catalogue",
)
TRACED = (
    "resolve_run",
    "recover_publication",
    "snapshot_config",
    "verify_config",
    "config_digests",
    *BUSINESS_STEPS,
    "build_documents",
    "publish_outputs",
)


@pytest.fixture
def etl_config(tmp_path: Path) -> Any:
    """Copie de etl/config dans tmp_path : les tests peuvent modifier les fichiers sans risque."""
    directory = tmp_path / "config"
    shutil.copytree(DEFAULT_CONFIG_DIR, directory)
    return load_etl_config(directory)


@pytest.fixture
def processed(tmp_path: Path) -> Path:
    directory = tmp_path / "processed"
    write_inputs(directory, sample_inputs())
    return directory


def trace(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Enregistre l'ordre des appels faits par run_enrich (fonctions vues par service.py)."""
    calls: list[str] = []
    for name in TRACED:
        original = getattr(service, name)

        def wrapper(*args: Any, _name: str = name, _original: Any = original, **kwargs: Any) -> Any:
            calls.append(_name)
            return _original(*args, **kwargs)

        monkeypatch.setattr(service, name, wrapper)
    return calls


def output_dir(processed: Path, run_id: str = RUN_ID) -> Path:
    return processed / run_id / "enriched"


def run_entries(processed: Path, run_id: str = RUN_ID) -> list[str]:
    return sorted(p.name for p in (processed / run_id).iterdir())


def test_run_enrich_publishes_the_three_documents(processed: Path, etl_config: Any) -> None:
    result = run_enrich(etl_config, processed_dir=processed)

    published = output_dir(processed)
    assert result.output_dir == published
    assert sorted(p.name for p in published.iterdir()) == sorted(
        ["places_enriched.json", "catalogue.json", "selection_report.json"]
    )
    assert run_entries(processed) == ["clean", "enriched", "hours"]
    catalogue = json.loads((published / "catalogue.json").read_bytes())
    assert tuple(p["place_id"] for p in catalogue["places"]) == result.selection.selected_ids()


def test_run_enrich_calls_each_step_once_in_order(
    processed: Path, etl_config: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls = trace(monkeypatch)

    run_enrich(etl_config, processed_dir=processed)

    assert calls == [
        "resolve_run",
        "recover_publication",
        "snapshot_config",  # lecture unique des octets de configuration
        "verify_config",  # rechargement depuis ces octets, comparaison, décisions
        *BUSINESS_STEPS,
        "build_documents",
        "config_digests",  # vérification finale, avant publication
        "publish_outputs",  # refait sa propre reprise, sans effet ici (non tracée)
    ]
    assert all(calls.count(name) == 1 for name in BUSINESS_STEPS)


def test_run_enrich_result(processed: Path, etl_config: Any) -> None:
    result = run_enrich(etl_config, processed_dir=processed)

    assert result.run_id == RUN_ID
    assert result.enriched_count == 6
    assert result.config == config_digests(etl_config.config_dir)
    assert [f.role for f in result.inputs] == ["clean_places", "duplicates", "places_hours"]
    assert result.recovery == ()
    assert result.publication.replaced is False
    for item in result.publication.files:
        assert item.sha256 == sha((result.output_dir / item.name).read_bytes())


def test_published_bytes_are_those_of_build_documents(
    processed: Path, etl_config: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    built: list[EnrichDocuments] = []
    original = service.build_documents

    def keep(computation: EnrichComputation) -> EnrichDocuments:
        built.append(original(computation))
        return built[-1]

    monkeypatch.setattr(service, "build_documents", keep)

    result = run_enrich(etl_config, processed_dir=processed)

    (documents,) = built
    for name, data in documents.files().items():
        assert (result.output_dir / name).read_bytes() == data


def test_second_run_gives_identical_bytes(processed: Path, etl_config: Any) -> None:
    first = run_enrich(etl_config, processed_dir=processed)
    before = {p.name: p.read_bytes() for p in first.output_dir.iterdir()}

    second = run_enrich(etl_config, processed_dir=processed)

    assert second.publication.replaced is True
    assert {p.name: p.read_bytes() for p in second.output_dir.iterdir()} == before


def test_run_enrich_uses_the_explicit_run(processed: Path, etl_config: Any) -> None:
    write_inputs(processed, sample_inputs(LATER_RUN), run_id=LATER_RUN)

    result = run_enrich(etl_config, run=RUN_ID, processed_dir=processed)

    assert result.run_id == RUN_ID
    assert output_dir(processed).is_dir()
    assert not output_dir(processed, LATER_RUN).exists()


def test_run_enrich_resolves_latest(processed: Path, etl_config: Any) -> None:
    write_inputs(processed, sample_inputs(LATER_RUN), run_id=LATER_RUN)

    result = run_enrich(etl_config, processed_dir=processed)

    assert result.run_id == LATER_RUN
    assert output_dir(processed, LATER_RUN).is_dir()
    assert not output_dir(processed).exists()


@pytest.mark.parametrize(
    ("missing", "fragment"),
    [("clean/places.json", "places.json"), ("hours/places_hours.json", "places_hours.json")],
    ids=["E3-absent", "E4-absent"],
)
def test_missing_input_is_an_input_error(
    processed: Path, etl_config: Any, missing: str, fragment: str
) -> None:
    (processed / RUN_ID / missing).unlink()

    with pytest.raises(EnrichInputError, match=fragment):
        run_enrich(etl_config, run=RUN_ID, processed_dir=processed)

    assert run_entries(processed) == ["clean", "hours"]


def test_no_input_at_all_is_an_input_error(tmp_path: Path, etl_config: Any) -> None:
    with pytest.raises(EnrichInputError, match="python -m etl transform"):
        run_enrich(etl_config, processed_dir=tmp_path / "vide")


def test_unreadable_configuration_is_reported(processed: Path, etl_config: Any) -> None:
    (etl_config.config_dir / "categories.yaml").unlink()

    with pytest.raises(EnrichError, match="^configuration : lecture impossible") as exc_info:
        run_enrich(etl_config, processed_dir=processed)

    assert isinstance(exc_info.value.__cause__, OSError)
    assert run_entries(processed) == ["clean", "hours"]


def test_invalid_decisions_are_a_config_error(processed: Path, etl_config: Any) -> None:
    (etl_config.config_dir / "catalogue_decisions.yaml").write_text(
        "version: 1\ndecisions:\n  - action: exclude\n", encoding="utf-8"
    )

    with pytest.raises(ConfigError) as exc_info:
        run_enrich(etl_config, processed_dir=processed)

    assert any("catalogue_decisions.yaml" in message for message in exc_info.value.errors)
    assert run_entries(processed) == ["clean", "hours"]


def test_selection_error_names_the_step(
    processed: Path, etl_config: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    def fail(*args: Any) -> None:
        raise SelectionError("candidats de catégorie sans quota dans curation.yaml : ['x']")

    monkeypatch.setattr(service, "select_catalogue", fail)

    with pytest.raises(EnrichError, match="^E5.6 sélection : candidats") as exc_info:
        run_enrich(etl_config, processed_dir=processed)

    assert exc_info.value.step == "E5.6 sélection"
    assert isinstance(exc_info.value.__cause__, SelectionError)  # erreur d'origine conservée
    assert run_entries(processed) == ["clean", "hours"]


def test_computation_error_names_the_step(
    processed: Path, etl_config: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    def fail(*args: Any) -> None:
        raise EnrichHoursError("repli inexploitable")

    monkeypatch.setattr(service, "compute_hours", fail)

    with pytest.raises(EnrichError, match="^E5.3 horaires : repli inexploitable"):
        run_enrich(etl_config, processed_dir=processed)


def test_publication_failure_keeps_previous_output(
    processed: Path, etl_config: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    first = run_enrich(etl_config, processed_dir=processed)
    before = {p.name: p.read_bytes() for p in first.output_dir.iterdir()}
    real_rename = os.rename

    def busy(source: Any, target: Any) -> None:
        if Path(target).name == ".enriched.previous":
            raise PermissionError(errno.EACCES, "Permission denied", str(source))
        real_rename(source, target)

    monkeypatch.setattr(os, "rename", busy)

    with pytest.raises(EnrichError, match="^publication : .*EACCES") as exc_info:
        run_enrich(etl_config, processed_dir=processed)

    assert isinstance(exc_info.value.__cause__, PublishError)
    assert {p.name: p.read_bytes() for p in first.output_dir.iterdir()} == before
    assert run_entries(processed) == ["clean", "enriched", "hours"]


def test_input_modified_during_processing_blocks_publication(
    processed: Path, etl_config: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    original = service.select_catalogue
    places = processed / RUN_ID / "clean" / "places.json"

    def modify_then_select(*args: Any) -> Any:
        places.write_bytes(places.read_bytes() + b"\n")
        return original(*args)

    monkeypatch.setattr(service, "select_catalogue", modify_then_select)

    with pytest.raises(EnrichError, match=r"^vérification des entrées : .*places\.json"):
        run_enrich(etl_config, processed_dir=processed)

    assert run_entries(processed) == ["clean", "hours"]


def test_configuration_modified_during_processing_blocks_publication(
    processed: Path, etl_config: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    original = service.compute_scores
    curation = etl_config.config_dir / "curation.yaml"

    def modify_then_score(*args: Any) -> Any:
        curation.write_bytes(curation.read_bytes() + b"# modification\n")
        return original(*args)

    monkeypatch.setattr(service, "compute_scores", modify_then_score)

    with pytest.raises(EnrichError, match="^vérification des entrées : .*configuration"):
        run_enrich(etl_config, processed_dir=processed)

    assert run_entries(processed) == ["clean", "hours"]


@pytest.mark.parametrize(
    "failing", ["compute_values", "apply_decisions", "select_catalogue", "build_documents"]
)
def test_failure_before_publication_publishes_nothing(
    processed: Path, etl_config: Any, monkeypatch: pytest.MonkeyPatch, failing: str
) -> None:
    first = run_enrich(etl_config, processed_dir=processed)
    before = {p.name: p.read_bytes() for p in first.output_dir.iterdir()}
    published: list[Any] = []
    monkeypatch.setattr(service, "publish_outputs", lambda *a: published.append(a))

    def fail(*args: Any) -> None:
        raise EnrichOutputError("panne simulée")

    monkeypatch.setattr(service, failing, fail)

    with pytest.raises(EnrichError, match="panne simulée"):
        run_enrich(etl_config, processed_dir=processed)

    assert published == []
    assert {p.name: p.read_bytes() for p in first.output_dir.iterdir()} == before


def test_inconsistent_documents_are_never_published(
    processed: Path, etl_config: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    original = service.build_documents

    def drop_last_selected(computation: EnrichComputation) -> EnrichDocuments:
        documents = original(computation)
        catalogue = json.loads(documents.catalogue)
        catalogue["places"].pop()
        return dataclasses.replace(documents, catalogue=json.dumps(catalogue).encode())

    monkeypatch.setattr(service, "build_documents", drop_last_selected)

    with pytest.raises(EnrichError, match="^contrôle des documents : .*selected_ids"):
        run_enrich(etl_config, processed_dir=processed)

    assert run_entries(processed) == ["clean", "hours"]


def test_failed_recovery_keeps_backup_and_stops_before_processing(
    processed: Path, etl_config: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    backup = processed / RUN_ID / ".enriched.previous"
    backup.mkdir()
    for name in ("places_enriched.json", "catalogue.json", "selection_report.json"):
        (backup / name).write_bytes(b"{}\n")
    calls = trace(monkeypatch)

    def busy(source: Any, target: Any) -> None:
        raise PermissionError(errno.EACCES, "Permission denied", str(source))

    monkeypatch.setattr(os, "rename", busy)

    with pytest.raises(EnrichError, match="^reprise : ") as exc_info:
        run_enrich(etl_config, processed_dir=processed)

    assert exc_info.value.recovery_path == backup
    assert str(backup) in str(exc_info.value)
    assert sorted(p.name for p in backup.iterdir()) == [
        "catalogue.json",
        "places_enriched.json",
        "selection_report.json",
    ]
    assert calls == ["resolve_run", "recover_publication"]  # aucun calcul lancé


def test_interrupted_publication_is_recovered_before_processing(
    processed: Path, etl_config: Any
) -> None:
    first = run_enrich(etl_config, processed_dir=processed)
    os.rename(first.output_dir, processed / RUN_ID / ".enriched.previous")

    result = run_enrich(etl_config, processed_dir=processed)

    assert result.recovery == (
        f"ancienne publication restaurée depuis {processed / RUN_ID / '.enriched.previous'}",
    )
    assert result.publication.replaced is True
    assert run_entries(processed) == ["clean", "enriched", "hours"]


# ---------------------------------------------------------------------------
# Empreintes de configuration : octets hachés = configuration utilisée
# ---------------------------------------------------------------------------


def edit(path: Path, old: str, new: str) -> None:
    text = path.read_text(encoding="utf-8")
    assert text.count(old) == 1
    path.write_bytes(text.replace(old, new).encode("utf-8"))


def published_inputs(result: Any) -> list[dict[str, Any]]:
    return [json.loads((result.output_dir / n).read_bytes())["inputs"] for n in OUTPUT_NAMES]


OUTPUT_NAMES = ("places_enriched.json", "catalogue.json", "selection_report.json")


def test_identical_configuration_is_accepted_and_digests_match_files(
    processed: Path, etl_config: Any
) -> None:
    directory = etl_config.config_dir

    result = run_enrich(etl_config, processed_dir=processed)

    assert result.config == ConfigDigests(
        sha((directory / "categories.yaml").read_bytes()),
        sha((directory / "curation.yaml").read_bytes()),
        sha((directory / "catalogue_decisions.yaml").read_bytes()),
    )
    enriched, catalogue, report = published_inputs(result)
    assert enriched["categories_sha256"] == result.config.categories_sha256
    for inputs in (enriched, catalogue, report):
        assert inputs["curation_sha256"] == result.config.curation_sha256
        assert inputs["decisions_sha256"] == result.config.decisions_sha256


@pytest.mark.parametrize(
    ("name", "old", "new"),
    [
        ("categories.yaml", "cost_mad: 50}", "cost_mad: 55}"),
        ("curation.yaml", "min_quality: 0.35", "min_quality: 0.36"),
    ],
)
def test_configuration_modified_after_loading_is_refused(
    processed: Path,
    etl_config: Any,
    monkeypatch: pytest.MonkeyPatch,
    name: str,
    old: str,
    new: str,
) -> None:
    calls = trace(monkeypatch)
    edit(etl_config.config_dir / name, old, new)  # après load_etl_config, avant run_enrich

    with pytest.raises(EnrichError, match=f"^configuration : {name} modifié") as exc_info:
        run_enrich(etl_config, processed_dir=processed)

    other = {"categories.yaml": "curation.yaml", "curation.yaml": "categories.yaml"}[name]
    assert other not in str(exc_info.value)  # chaque fichier est vérifié séparément
    assert calls == [
        "resolve_run",
        "recover_publication",
        "snapshot_config",
        "verify_config",
        "load_catalogue_decisions",  # depuis les octets lus, avant la comparaison
    ]  # aucune entrée chargée, aucun calcul lancé
    assert run_entries(processed) == ["clean", "hours"]


def test_configuration_made_invalid_after_loading_is_refused(
    processed: Path, etl_config: Any
) -> None:
    (etl_config.config_dir / "curation.yaml").write_text("version: 1\n", encoding="utf-8")

    with pytest.raises(EnrichError, match="^configuration : .*désormais invalides.*curation"):
        run_enrich(etl_config, processed_dir=processed)

    assert run_entries(processed) == ["clean", "hours"]


def test_decisions_modified_during_processing_block_publication(
    processed: Path, etl_config: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    original = service.compute_values
    decisions = etl_config.config_dir / "catalogue_decisions.yaml"

    def modify_then_compute(*args: Any) -> Any:
        decisions.write_bytes(decisions.read_bytes() + b"# modification\n")
        return original(*args)

    monkeypatch.setattr(service, "compute_values", modify_then_compute)

    with pytest.raises(EnrichError, match=r"^vérification des entrées : .*configuration"):
        run_enrich(etl_config, processed_dir=processed)

    assert run_entries(processed) == ["clean", "hours"]


def test_absent_decisions_file_keeps_null_digest(processed: Path, etl_config: Any) -> None:
    (etl_config.config_dir / "catalogue_decisions.yaml").unlink()

    result = run_enrich(etl_config, processed_dir=processed)

    assert result.config.decisions_sha256 is None
    assert all(inputs["decisions_sha256"] is None for inputs in published_inputs(result))


def test_comment_change_after_loading_updates_the_digest(processed: Path, etl_config: Any) -> None:
    curation = etl_config.config_dir / "curation.yaml"
    before = sha(curation.read_bytes())
    curation.write_bytes(curation.read_bytes() + b"# commentaire ajout\xc3\xa9\n")

    result = run_enrich(etl_config, processed_dir=processed)

    assert result.config.curation_sha256 == sha(curation.read_bytes()) != before
    assert all(i["curation_sha256"] == sha(curation.read_bytes()) for i in published_inputs(result))


def test_decisions_used_are_those_of_the_hashed_bytes(
    processed: Path, etl_config: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    decisions = etl_config.config_dir / "catalogue_decisions.yaml"
    decisions.write_text(
        f"version: 1\ndecisions:\n  - action: exclude\n    place_id: {pid(2)}\n    reason: fermé\n",
        encoding="utf-8",
    )
    hashed = decisions.read_bytes()
    original = service.snapshot_config

    def snapshot_then_change(config_dir: Path) -> Any:
        snapshot = original(config_dir)
        decisions.write_text("version: 1\ndecisions: []\n", encoding="utf-8")  # après lecture
        return snapshot

    monkeypatch.setattr(service, "snapshot_config", snapshot_then_change)

    # La modification est détectée avant publication…
    with pytest.raises(EnrichError, match="^vérification des entrées"):
        run_enrich(etl_config, processed_dir=processed)

    # … et les décisions chargées sont bien celles des octets hachés, pas du fichier actuel.
    snapshot = service.ConfigSnapshot(files=original(etl_config.config_dir).files, decisions=hashed)
    loaded = service.verify_config(etl_config, snapshot)
    assert [d.model_dump()["place_id"] for d in loaded.decisions] == [pid(2)]
    assert snapshot.digests().decisions_sha256 == sha(hashed)


def test_verify_config_reloads_from_snapshot_bytes(etl_config: Any) -> None:
    snapshot = service.snapshot_config(etl_config.config_dir)
    assert snapshot.digests() == config_digests(etl_config.config_dir)
    service.verify_config(etl_config, snapshot)  # identique : accepté

    categories = snapshot.files["categories.yaml"].replace(b"cost_mad: 50}", b"cost_mad: 51}")
    changed = dataclasses.replace(snapshot, files={**snapshot.files, "categories.yaml": categories})

    with pytest.raises(EnrichError, match="^configuration : categories.yaml modifié"):
        service.verify_config(etl_config, changed)
