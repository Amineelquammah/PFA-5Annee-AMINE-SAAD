"""E6.2 : conversion de la publication E5.7 en colonnes (etl/load/mapping.py, ADR 007).

Sans base de données : on vérifie les valeurs produites, jamais leur écriture (E6.3).
"""

from __future__ import annotations

import copy
import dataclasses
import json
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest

from app.models import Poi
from app.models.enums import (
    CoordPrecision,
    HoursStatus,
    OsmType,
    PoiSource,
    SelectionPhase,
    TourismRelevance,
    ValueOrigin,
)
from etl.enrich.hours import EnrichHoursError
from etl.enrich.service import run_enrich
from etl.load import mapping
from etl.load.mapping import (
    LoadMappingError,
    LoadPlan,
    build_load_plan,
    category_default_hours,
    category_values,
    e4_format_problem,
    poi_values,
)
from etl.load.reader import Publication, read_publication
from etl.settings import EtlConfig
from etl.transform.provenance import BatchRef, SourceRef
from etl.transform.validate import build_attributes
from tests.unit.enrich_helpers import write_inputs
from tests.unit.load_helpers import (
    FILLER_FIRST_ID,
    assumed_values,
    copy_config,
    documents,
    enriched_copy,
    place_record,
    sample_places,
    weekly,
    write_documents,
)
from tests.unit.test_enrich_service import sample_inputs


@pytest.fixture
def config(tmp_path: Path) -> EtlConfig:
    return copy_config(tmp_path)


def publication_of(
    tmp_path: Path, config: EtlConfig, places: list[dict[str, Any]] | None = None, **kwargs: Any
) -> Publication:
    processed = tmp_path / "processed"
    write_documents(processed, documents(config, places, **kwargs))
    return read_publication(processed, "latest", config.config_dir, config.categories)


def mapping_problems(record: dict[str, Any]) -> tuple[str, ...]:
    with pytest.raises(LoadMappingError) as error:
        poi_values(record)
    return error.value.problems


# ---------------------------------------------------------------------------
# Un lieu : colonnes de la section 5
# ---------------------------------------------------------------------------


def test_place_columns() -> None:
    record = place_record(4595271890, category="museum", rank=7, rank_in_category=2)

    values = poi_values(record)

    assert values["place_id"] == "osm:node/4595271890"
    assert values["source"] is PoiSource.OSM
    assert (values["osm_type"], values["osm_id"]) == (OsmType.NODE, 4595271890)
    assert values["name"] == "Lieu 4595271890"
    assert values["category_code"] == "museum"
    assert values["tags"] == {"name": "Lieu 4595271890"}
    assert (values["lon"], values["lat"]) == (-7.9891608, 31.6258257)
    assert values["coord_precision"] is CoordPrecision.EXACT
    assert values["is_active"] is True
    assert (values["rank"], values["rank_in_category"], values["phase"]) == (
        7,
        2,
        SelectionPhase.TARGET,
    )
    assert values["tourism_relevance"] is TourismRelevance.PRIMARY


def test_produced_keys_are_pois_columns_except_documented_ones() -> None:
    """category_code (-> category_id) et lon/lat (-> geom) sont résolus par E6.3."""
    values = poi_values(place_record(1))

    columns = set(Poi.__table__.columns.keys())
    assert set(values) - columns == {"category_code", "lon", "lat"}
    assert columns - set(values) == {
        "id",
        "category_id",
        "geom",
        "catalogue_load_id",
        "popularity_score",
        "embedding",
        "curation_status",
        "created_at",
        "updated_at",
    }


@pytest.mark.parametrize(
    ("osm_type", "osm_id", "precision"),
    [
        ("node", 1, CoordPrecision.EXACT),
        ("way", 2_147_483_648, CoordPrecision.APPROX_CENTER),
        ("relation", 14_419_694_301, CoordPrecision.APPROX_CENTER),
    ],
)
def test_osm_reference_is_deduced_from_place_id(
    osm_type: str, osm_id: int, precision: CoordPrecision
) -> None:
    values = poi_values(place_record(osm_id, osm_type=osm_type))

    assert values["osm_type"] == OsmType(osm_type)
    assert values["osm_id"] == osm_id
    assert values["coord_precision"] is precision


@pytest.mark.parametrize(
    ("variants", "name_fr", "name_ar"),
    [
        ({"name:fr": "Musée", "name:ar": "متحف", "name(ar)": "autre"}, "Musée", "متحف"),
        ({"name(ar)": "متحف"}, None, "متحف"),
        ({"name:en": "Museum"}, None, None),
    ],
)
def test_name_variants(variants: dict[str, str], name_fr: str | None, name_ar: str | None) -> None:
    record = place_record(1)
    record["name"]["variants"] = variants

    values = poi_values(record)

    assert (values["name_fr"], values["name_ar"]) == (name_fr, name_ar)


def test_names_longer_than_the_columns_are_refused_not_truncated() -> None:
    record = place_record(1)
    record["name"]["display"] = "x" * 256
    record["name"]["variants"]["name:fr"] = "y" * 300

    problems = mapping_problems(record)

    assert "osm:node/1 : name.display : 256 caractères, au plus 255 (aucune troncature)" in problems
    assert any('name:fr"] : 300 caractères' in problem for problem in problems)


def test_description_is_taken_only_when_present() -> None:
    present = place_record(1)
    present["attributes"]["description"].update(status="present", value="Ancien palais")
    invalid = place_record(2)
    invalid["attributes"]["description"].update(status="invalid", value=None, raw="?")

    assert poi_values(present)["description_text"] == "Ancien palais"
    assert poi_values(invalid)["description_text"] is None
    assert poi_values(place_record(3))["description_text"] is None


# ---------------------------------------------------------------------------
# Adresse (D7)
# ---------------------------------------------------------------------------


def with_address(street: str | None, **tags: str) -> dict[str, Any]:
    record = place_record(1)
    if street is not None:
        record["attributes"]["street"].update(status="present", value=street, raw=street)
    record["tags"].update(tags)
    return record


def test_full_address_uses_normalized_street_and_raw_tags() -> None:
    record = with_address(
        "Rue d'Agnaou",
        **{
            "addr:street": "Rue d’Agnaou",  # brut, apostrophe typographique
            "addr:housenumber": "5",
            "addr:postcode": "40 000",
            "addr:city": "marrakech",
            "addr:housename": "Dar",
            "addr:suburb": "Médina",
        },
    )

    assert poi_values(record)["address"] == {
        "street": "Rue d'Agnaou",
        "housenumber": "5",
        "postcode": "40 000",
        "city": "marrakech",
    }


def test_partial_address_contains_only_present_elements() -> None:
    assert poi_values(with_address(None, **{"addr:postcode": "40000"}))["address"] == {
        "postcode": "40000"
    }
    assert poi_values(with_address("Derb Hammam"))["address"] == {"street": "Derb Hammam"}


def test_no_address_element_gives_null() -> None:
    record = with_address(None, **{"addr:housename": "Dar", "addr:suburb": "Médina"})

    assert poi_values(record)["address"] is None


# ---------------------------------------------------------------------------
# Horaires (D8) et valeurs pratiques
# ---------------------------------------------------------------------------


def test_parsed_hours_fill_the_weekly_column() -> None:
    values = poi_values(place_record(1, hours="Mo-Su 09:00-18:00"))

    assert values["opening_hours_raw"] == "Mo-Su 09:00-18:00"
    assert values["opening_hours"] == weekly()
    assert values["hours_status"] is HoursStatus.OSM_PARSED
    assert values["assumed_opening_hours"] is None


def test_unknown_hours_stay_unknown_and_assumed_hours_are_separate() -> None:
    assumed = {"raw": "Mo-Su 08:00-20:00", "weekly": weekly("08:00", "20:00"), "is_24_7": False}

    values = poi_values(place_record(1, hours=None, assumed=assumed))

    assert values["opening_hours_raw"] is None
    assert values["opening_hours"] is None  # jamais rempli avec les horaires supposés
    assert values["hours_status"] is HoursStatus.UNKNOWN
    assert values["assumed_opening_hours"] == assumed


def test_unparsed_hours_keep_their_raw_value_without_grid() -> None:
    record = place_record(1)
    record["values"]["opening_hours"]["record"].update(hours_status="osm_unparsed", raw="sunset")

    values = poi_values(record)

    assert (values["opening_hours_raw"], values["opening_hours"]) == ("sunset", None)
    assert values["hours_status"] is HoursStatus.OSM_UNPARSED


def test_practical_values_and_their_origins() -> None:
    record = place_record(1)
    record["values"]["cost_mad"].update(value=12.5, origin="osm")

    values = poi_values(record)

    assert values["estimated_cost_mad"] == Decimal("12.5")
    assert values["cost_origin"] is ValueOrigin.OSM
    assert values["visit_duration_min"] == 60
    assert values["duration_origin"] is ValueOrigin.ESTIMATED


def test_missing_practical_values_are_null_with_null_origin() -> None:
    record = place_record(1)
    for key in ("cost_mad", "visit_duration_min"):
        record["values"][key].update(value=None, status="missing", origin=None)

    values = poi_values(record)

    assert values["estimated_cost_mad"] is None
    assert values["cost_origin"] is None
    assert values["visit_duration_min"] is None
    assert values["duration_origin"] is None


@pytest.mark.parametrize(
    ("change", "expected"),
    [
        ({"value": None}, "valeur présente sans valeur ou sans origine"),
        ({"origin": None}, "valeur présente sans valeur ou sans origine"),
        ({"status": "missing"}, "valeur manquante avec une valeur ou une origine"),
        ({"status": "unknown"}, "statut 'unknown' inconnu"),
        ({"origin": "guessed"}, "valeur 'guessed' inconnue"),
    ],
)
def test_value_and_origin_must_be_consistent(change: dict[str, Any], expected: str) -> None:
    record = place_record(1)
    record["values"]["cost_mad"].update(change)

    assert any(expected in problem for problem in mapping_problems(record))


# ---------------------------------------------------------------------------
# Nombres (D-B) : Decimal(repr(x)), aucun arrondi, entiers stricts
# ---------------------------------------------------------------------------


def test_scores_are_converted_exactly() -> None:
    record = place_record(1)
    record["scores"].update(quality=0.925, rank_score=0.28125)
    record["scores"]["osm_notoriety_proxy"]["score"] = 1  # entier : écrit ainsi par E5

    values = poi_values(record)

    assert values["data_quality"] == Decimal("0.925")
    assert values["rank_score"] == Decimal("0.28125")
    assert values["osm_notoriety_proxy"] == Decimal("1")
    assert all(isinstance(values[k], Decimal) for k in ("data_quality", "rank_score"))


@pytest.mark.parametrize("value", [0.521875, 0.000001, 1e-06, 0, 1, 0.1])
def test_decimal_of_repr_is_the_written_value(value: float) -> None:
    assert mapping.to_decimal(value, 6) == Decimal(repr(value))
    assert str(mapping.to_decimal(0.521875, 6)) == "0.521875"


@pytest.mark.parametrize(
    ("path", "value", "expected"),
    [
        (("scores", "quality"), 0.1234567, "0.1234567 a plus de 6 décimales (aucun arrondi)"),
        (("scores", "rank_score"), 1.000001, "1.000001 hors de [0, 1]"),
        (("scores", "rank_score"), -0.5, "-0.5 hors de [0, 1]"),
        (("scores", "osm_notoriety_proxy", "score"), 2, "2 hors de [0, 1]"),
        (("scores", "quality"), True, "nombre attendu (True)"),
        (("values", "cost_mad", "value"), 12.345, "12.345 a plus de 2 décimales"),
        (("values", "cost_mad", "value"), -1, "-1 hors de [0, 1000000["),
        (("values", "cost_mad", "value"), 1_000_000, "1000000 hors de [0, 1000000["),
        (("values", "visit_duration_min", "value"), 60.0, "entier attendu (60.0)"),
        (("values", "visit_duration_min", "value"), 0, "entier > 0 attendu (0)"),
        (("selection", "rank"), 2.0, "entier attendu (2.0)"),
        (("selection", "rank_in_category"), False, "entier attendu (False)"),
        (("selection", "rank"), 0, "entier > 0 attendu (0)"),
    ],
)
def test_numbers_outside_the_contract_are_refused(
    path: tuple[str, ...], value: Any, expected: str
) -> None:
    record = place_record(1)
    parent = record
    for key in path[:-1]:
        parent = parent[key]
    parent[path[-1]] = value

    problems = mapping_problems(record)

    field = ".".join(path[:-1] if path[-1] == "value" else path)  # libellé du champ
    assert any(problem.startswith(f"osm:node/1 : {field} : ") for problem in problems), problems
    assert any(expected in problem for problem in problems), problems


def test_non_finite_numbers_are_refused_by_the_conversion() -> None:
    record = place_record(1)
    record["scores"]["quality"] = float("nan")
    record["values"]["cost_mad"]["value"] = float("inf")

    problems = mapping_problems(record)

    assert any("scores.quality : nombre non fini refusé (nan)" in p for p in problems)
    assert any("values.cost_mad : nombre non fini refusé (inf)" in p for p in problems)


@pytest.mark.parametrize(
    ("path", "value", "expected"),
    [
        (("coordinates", "precision"), "rough", "coordinates.precision : valeur 'rough' inconnue"),
        (("tourism_relevance", "value"), "major", "tourism_relevance.value : valeur 'major'"),
        (("selection", "phase"), "bonus", "selection.phase : valeur 'bonus' inconnue"),
        (
            ("values", "opening_hours", "record", "hours_status"),
            "guessed",
            "values.opening_hours : valeur 'guessed' inconnue",
        ),
    ],
)
def test_enumerations_are_checked(path: tuple[str, ...], value: str, expected: str) -> None:
    record = place_record(1)
    parent = record
    for key in path[:-1]:
        parent = parent[key]
    parent[path[-1]] = value

    assert any(expected in problem for problem in mapping_problems(record))


def test_all_problems_of_a_place_are_reported_together() -> None:
    record = place_record(1)
    record["scores"]["quality"] = 2
    record["selection"]["phase"] = "bonus"
    record["coordinates"]["precision"] = "rough"

    assert len(mapping_problems(record)) == 3


# ---------------------------------------------------------------------------
# enriched (D3)
# ---------------------------------------------------------------------------


def test_enriched_is_a_deep_copy_of_the_complete_record() -> None:
    record = place_record(1, rank=4, rank_in_category=3, phase="fill")
    original = copy.deepcopy(record)

    values = poi_values(record)

    assert values["enriched"] == original
    assert values["enriched"]["selection"] == {"rank": 4, "rank_in_category": 3, "phase": "fill"}
    # Copie profonde : aucune liaison avec l'enregistrement source, dans un sens ou dans l'autre.
    values["enriched"]["scores"]["quality"] = 0
    values["enriched"]["selection"]["rank"] = 99
    values["tags"]["name"] = "modifié"
    values["opening_hours"]["mo"].clear()
    assert record == original


def test_selection_columns_equal_enriched_selection() -> None:
    values = poi_values(place_record(1, rank=12, rank_in_category=5, phase="minimum"))

    selection = values["enriched"]["selection"]
    assert values["rank"] == selection["rank"]
    assert values["rank_in_category"] == selection["rank_in_category"]
    assert values["phase"] == selection["phase"]


def test_enriched_keeps_numbers_as_written() -> None:
    values = poi_values(place_record(1))

    assert values["enriched"]["scores"]["rank_score"] == 0.521875
    assert type(values["enriched"]["scores"]["rank_score"]) is float
    assert type(values["enriched"]["values"]["cost_mad"]["value"]) is int


# ---------------------------------------------------------------------------
# Horaires par défaut des catégories (D8)
# ---------------------------------------------------------------------------


def test_option_a_published_values_are_used(tmp_path: Path, config: EtlConfig) -> None:
    published = assumed_values(config)

    result = category_default_hours(publication_of(tmp_path, config))

    assert result == published
    assert set(result) == set(config.categories.codes)


def test_option_a_several_distinct_values_are_refused(tmp_path: Path, config: EtlConfig) -> None:
    published = assumed_values(config)
    places = sample_places()
    other = copy.deepcopy(published["cafe"])
    other["weekly"]["su"] = []
    enriched = [enriched_copy(p) for p in places]
    enriched += [
        place_record(FILLER_FIRST_ID + i, category=code, hours=None, assumed=value, selected=False)
        for i, (code, value) in enumerate(sorted(published.items()))
    ]
    enriched.append(
        place_record(
            FILLER_FIRST_ID + 99, category="cafe", hours=None, assumed=other, selected=False
        )  # fmt: skip
    )

    with pytest.raises(LoadMappingError) as error:
        category_default_hours(publication_of(tmp_path, config, places, enriched_places=enriched))

    assert error.value.problems == (
        "catégorie cafe : 2 horaires supposés distincts publiés par E5.3 (une seule valeur "
        "attendue)",
    )


def test_option_a_raw_different_from_categories_yaml_is_refused(
    tmp_path: Path, config: EtlConfig
) -> None:
    docs = documents(config)
    filler = next(p for p in docs.enriched["places"] if p["category"] == "museum" and
                  p["values"]["assumed_opening_hours"]["status"] == "present")  # fmt: skip
    filler["values"]["assumed_opening_hours"]["value"]["raw"] = "Mo-Fr 10:00-17:00"
    write_documents(tmp_path / "processed", docs)
    publication = read_publication(
        tmp_path / "processed", "latest", config.config_dir, config.categories
    )

    with pytest.raises(LoadMappingError) as error:
        category_default_hours(publication)

    assert error.value.problems == (
        "catégorie museum : horaires supposés publiés 'Mo-Fr 10:00-17:00' différents du repli de "
        "categories.yaml ('Mo-Su 09:00-18:00')",
    )


def without_published(config: EtlConfig, *codes: str) -> list[dict[str, Any]]:
    """places_enriched sans aucun horaire supposé publié pour `codes`."""
    places = sample_places()
    published = {k: v for k, v in assumed_values(config).items() if k not in codes}
    return [enriched_copy(p) for p in places] + [
        place_record(FILLER_FIRST_ID + i, category=code, hours=None, assumed=value, selected=False)
        for i, (code, value) in enumerate(sorted(published.items()))
    ]


def test_option_b_serves_only_categories_without_published_value(
    tmp_path: Path, config: EtlConfig, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls: list[date] = []
    original = mapping.fallback_hours

    def traced(categories: Any, reference: date) -> Any:
        calls.append(reference)
        return original(categories, reference)

    monkeypatch.setattr(mapping, "fallback_hours", traced)
    publication = publication_of(
        tmp_path,
        config,
        sample_places(),
        enriched_places=without_published(config, "restaurant"),
    )

    result = category_default_hours(publication)

    assert calls == [date(2026, 12, 6)]  # date de référence d'E5.3 (osm_data_as_of le plus récent)
    assert result == assumed_values(config)
    assert (
        result["restaurant"]["raw"]
        == config.categories.get("restaurant").fallback_opening_hours.value
    )


def test_option_b_is_not_used_when_every_category_has_a_published_value(
    tmp_path: Path, config: EtlConfig, monkeypatch: pytest.MonkeyPatch
) -> None:
    def forbidden(*args: Any) -> Any:
        raise AssertionError("secours appelé sans nécessité")

    monkeypatch.setattr(mapping, "fallback_hours", forbidden)

    assert len(category_default_hours(publication_of(tmp_path, config))) == 9


def test_option_b_without_reference_date_is_refused(tmp_path: Path, config: EtlConfig) -> None:
    enriched = without_published(config, "restaurant", "cafe")
    for place in enriched:
        for source in place["sources"]:
            for batch in source["batches"]:
                del batch["osm_data_as_of"]
    publication = publication_of(tmp_path, config, sample_places(), enriched_places=enriched)

    with pytest.raises(LoadMappingError) as error:
        category_default_hours(publication)

    (problem,) = error.value.problems
    assert "sans horaires supposés publiés ; secours impossible" in problem
    assert {"cafe", "restaurant"} <= set(
        problem.removeprefix("catégories ").split(" sans")[0].split(", ")
    )
    assert "aucune date osm_data_as_of" in problem


def test_option_b_invalid_fallback_is_refused(
    tmp_path: Path, config: EtlConfig, monkeypatch: pytest.MonkeyPatch
) -> None:
    def refuse(*args: Any) -> Any:
        raise EnrichHoursError("horaires de repli invalides :\n- repli de « restaurant »")

    monkeypatch.setattr(mapping, "fallback_hours", refuse)
    publication = publication_of(
        tmp_path, config, sample_places(), enriched_places=without_published(config, "restaurant")
    )

    with pytest.raises(LoadMappingError) as error:
        category_default_hours(publication)

    (problem,) = error.value.problems
    assert problem.startswith(
        "catégories restaurant sans horaires supposés publiés ; secours refusé"
    )
    assert "repli de « restaurant »" in problem


def test_option_b_result_not_in_e4_format_is_refused(
    tmp_path: Path, config: EtlConfig, monkeypatch: pytest.MonkeyPatch
) -> None:
    original = mapping.fallback_hours

    def truncated(categories: Any, reference: date) -> Any:
        result = original(categories, reference)
        hours = result["restaurant"]
        result["restaurant"] = dataclasses.replace(hours, weekly={"mo": hours.weekly["mo"]})
        return result

    monkeypatch.setattr(mapping, "fallback_hours", truncated)
    publication = publication_of(
        tmp_path, config, sample_places(), enriched_places=without_published(config, "restaurant")
    )

    with pytest.raises(LoadMappingError) as error:
        category_default_hours(publication)

    assert error.value.problems[0].startswith(
        "catégorie restaurant : secours non conforme au format E4 : "
        "weekly doit contenir les 7 jours"
    )


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ({"raw": "x", "weekly": weekly(), "is_24_7": False}, None),
        ({"raw": "x", "weekly": {**weekly(), "su": []}, "is_24_7": False}, None),
        ({"raw": None, "weekly": weekly(), "is_24_7": False}, "raw ou is_24_7"),
        ({"raw": "x", "weekly": weekly(), "is_24_7": "no"}, "raw ou is_24_7"),
        ({"raw": "x", "weekly": {"mo": []}, "is_24_7": False}, "weekly doit contenir les 7 jours"),
        (
            {"raw": "x", "weekly": {**weekly(), "mo": [{"start": "09:00"}]}, "is_24_7": False},
            "weekly.mo : plages {start, end, state} attendues",
        ),
    ],
)
def test_e4_format(value: dict[str, Any], expected: str | None) -> None:
    problem = e4_format_problem(value)

    assert problem == expected if expected is None else expected in problem


def test_category_values(config: EtlConfig) -> None:
    museum = config.categories.get("museum")
    hours = {"raw": "Mo-Su 09:00-18:00", "weekly": weekly(), "is_24_7": False}

    values = category_values(museum, hours)

    assert values == {
        "code": "museum",
        "name_fr": museum.name_fr,
        "name_en": museum.name_en,
        "icon": museum.icon,
        "default_duration_min": museum.estimated_defaults.visit_duration_min,
        "default_cost_mad": museum.estimated_defaults.cost_mad,
        "default_opening_hours": hours,
    }
    values["default_opening_hours"]["weekly"]["mo"].clear()
    assert hours["weekly"]["mo"]  # copie profonde


# ---------------------------------------------------------------------------
# Plan de chargement
# ---------------------------------------------------------------------------


def test_load_plan(tmp_path: Path, config: EtlConfig) -> None:
    publication = publication_of(tmp_path, config)

    plan = build_load_plan(publication)

    assert isinstance(plan, LoadPlan)
    assert plan.run_id == publication.run_id
    assert plan.catalogue_sha256 == publication.catalogue_sha256
    assert plan.enriched_sha256 == publication.enriched_sha256
    assert plan.curation_sha256 == publication.curation_sha256
    assert plan.categories_sha256 == publication.categories_sha256
    assert plan.decisions_sha256 == publication.decisions_sha256
    assert plan.places_count == 3
    assert [c["code"] for c in plan.categories] == [c.code for c in config.categories.by_priority()]
    assert [p["rank"] for p in plan.pois] == [1, 2, 3]
    assert all(c["default_opening_hours"] is not None for c in plan.categories)


def test_load_plan_orders_places_by_rank(tmp_path: Path, config: EtlConfig) -> None:
    places = sample_places()
    places.reverse()

    plan = build_load_plan(publication_of(tmp_path, config, places))

    assert [p["place_id"] for p in plan.pois] == [
        "osm:node/1",
        "osm:way/2",
        "osm:relation/14419694301",
    ]


def test_load_plan_is_deterministic(tmp_path: Path, config: EtlConfig) -> None:
    publication = publication_of(tmp_path, config)

    assert build_load_plan(publication) == build_load_plan(publication)


def test_load_plan_reports_problems_of_every_place_and_category(
    tmp_path: Path, config: EtlConfig, monkeypatch: pytest.MonkeyPatch
) -> None:
    places = sample_places()
    places[0]["scores"]["quality"] = 1.5
    places[2]["values"]["visit_duration_min"]["value"] = 0
    monkeypatch.setattr(mapping, "fallback_hours", lambda *a: (_ for _ in ()).throw(
        EnrichHoursError("repli invalide")))  # fmt: skip
    publication = publication_of(
        tmp_path, config, places, enriched_places=without_published(config, "cafe")
    )

    with pytest.raises(LoadMappingError) as error:
        build_load_plan(publication)

    problems = error.value.problems
    assert len(problems) == 3
    assert problems[0].startswith("osm:node/1 : scores.quality")
    assert problems[1].startswith("osm:relation/14419694301 : values.visit_duration_min")
    assert problems[2].startswith("catégories cafe sans horaires supposés publiés")


# ---------------------------------------------------------------------------
# Contrat réel E5.7 : publication produite par run_enrich, puis lecture et conversion
# ---------------------------------------------------------------------------


def complete_e3_places(inputs: dict[str, Any]) -> dict[str, Any]:
    """Complète les lieux E3 simplifiés des tests E5 au format réel d'E3 : E3 produit toujours
    name.variants (NameInfo.to_dict) et les 11 attributs suivis (build_attributes), présents,
    manquants ou invalides. Les attributs déjà fournis par l'échantillon sont conservés."""
    for place in inputs["clean_places"]["places"]:
        osm_type, osm_id = place["place_id"].removeprefix("osm:").split("/")
        batches = tuple(
            BatchRef(b["batch"], b.get("retrieved_at"), b["osm_data_as_of"])
            for b in place["sources"][0]["batches"]
        )
        built = build_attributes(place["tags"], SourceRef(osm_type, int(osm_id), batches))
        place["attributes"] = {
            name: place["attributes"].get(name, attribute.to_dict())
            for name, attribute in built.items()
        }
        place["name"].setdefault("variants", {"name": place["name"]["display"]})
    return inputs


def test_real_e57_publication_is_read_and_converted(tmp_path: Path, config: EtlConfig) -> None:
    """Garde-fou contre une dérive entre le contrat E5.7 et le chargeur : les trois fichiers
    sont produits par le vrai run_enrich (E5.1 à E5.7) sur des entrées E3/E4 de test."""
    processed = tmp_path / "processed"
    write_inputs(processed, complete_e3_places(sample_inputs()))
    run_enrich(config, processed_dir=processed)

    publication = read_publication(processed, "latest", config.config_dir, config.categories)
    plan = build_load_plan(publication)

    catalogue = json.loads((publication.run_dir / "enriched" / "catalogue.json").read_bytes())
    assert plan.places_count == catalogue["count"] == len(catalogue["places"]) > 0
    assert [poi["enriched"] for poi in plan.pois] == sorted(
        catalogue["places"], key=lambda place: place["selection"]["rank"]
    )
    for poi in plan.pois:
        source = poi["enriched"]
        assert poi["place_id"] == source["place_id"]
        assert poi["rank"] == source["selection"]["rank"]
        assert poi["data_quality"] == Decimal(repr(source["scores"]["quality"]))
        assert (poi["lon"], poi["lat"]) == (
            source["coordinates"]["lon"],
            source["coordinates"]["lat"],
        )
    assert len(plan.categories) == len(config.categories.codes)
    assert all(c["default_opening_hours"]["raw"] for c in plan.categories)
