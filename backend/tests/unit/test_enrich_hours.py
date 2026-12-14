"""E5.3 : horaires observés (E4 intact) et horaires supposés des catégories (docs/adr/006, D6)."""

from __future__ import annotations

import copy
import dataclasses
import hashlib
import json
from datetime import date
from pathlib import Path
from typing import Any

import pytest

from etl.enrich.hours import (
    AssumedHours,
    EnrichHoursError,
    ObservedHours,
    PlaceHours,
    compute_hours,
    fallback_hours,
    observed_hours,
    place_hours,
)
from etl.enrich.inputs import load_inputs
from etl.enrich.schema import JoinedPlace
from etl.enrich.values import CATEGORIES_SOURCE
from etl.settings import CategoriesConfig
from tests.unit.enrich_helpers import (
    OSM_AS_OF,
    clean_place,
    hours_record,
    pid,
    sample_documents,
    write_inputs,
)
from tests.unit.transform_helpers import default_config

REFERENCE = date(2026, 12, 6)  # date de OSM_AS_OF
LATER_AS_OF = "2026-12-06T12:30:00Z"
DAYS = ("mo", "tu", "we", "th", "fr", "sa", "su")
FORBIDDEN_KEYS = {"hours_status", "parse_status"}

# Repli attendu de chaque catégorie de etl/config/categories.yaml : (début, fin), tous les jours.
EXPECTED_FALLBACKS = {
    "museum": ("Mo-Su 09:00-18:00", "09:00", "18:00"),
    "religious_site": ("Mo-Su 09:00-18:00", "09:00", "18:00"),
    "hammam_spa": ("Mo-Su 10:00-21:00", "10:00", "21:00"),
    "monument": ("Mo-Su 09:00-17:00", "09:00", "17:00"),
    "garden_park": ("Mo-Su 08:00-19:00", "08:00", "19:00"),
    "square_viewpoint": ("24/7", "00:00", "24:00"),
    "souk_craft": ("Mo-Su 09:00-20:00", "09:00", "20:00"),
    "restaurant": ("Mo-Su 12:00-23:00", "12:00", "23:00"),
    "cafe": ("Mo-Su 08:00-23:00", "08:00", "23:00"),
}


def categories() -> CategoriesConfig:
    return default_config().categories


def categories_with(fallbacks: dict[str, str] | None = None, drop: str | None = None):
    """Configuration réelle modifiée : replis remplacés, ou une catégorie retirée."""
    data = categories().model_dump(mode="python")
    data["categories"] = [c for c in data["categories"] if c["code"] != drop]
    for category in data["categories"]:
        if fallbacks and category["code"] in fallbacks:
            category["fallback_opening_hours"]["value"] = fallbacks[category["code"]]
    return CategoriesConfig.model_validate(data)


def source_attribute(osm_id: int = 1) -> dict[str, Any]:
    """source_attribute E4 d'un tag opening_hours présent (copie de l'attribut E3)."""
    return {
        "tag": "opening_hours",
        "status": "present",
        "provenance": {
            "origin": "osm",
            "source": pid(osm_id),
            "collections": [
                {
                    "batch": "museum",
                    "retrieved_at": "2026-12-06T12:19:07+00:00",
                    "osm_data_as_of": OSM_AS_OF,
                },
                {
                    "batch": "monument",
                    "retrieved_at": "2026-12-06T12:31:00+00:00",
                    "osm_data_as_of": LATER_AS_OF,
                },
            ],
        },  # fmt: skip
        "alternatives": [],
    }


def joined(
    category: str = "museum",
    parse_status: str = "missing",
    raw: str | None = None,
    osm_id: int = 1,
    **record: Any,
) -> JoinedPlace:
    """Lieu joint ; `record` complète l'enregistrement E4 opening_hours (weekly, always_closed…)."""
    hours = hours_record(osm_id, category=category, parse_status=parse_status, raw=raw)
    hours["opening_hours"].update(record)
    if parse_status != "missing":
        hours["source_attribute"] = source_attribute(osm_id)
    place = clean_place(osm_id, category=category)
    return JoinedPlace(pid(osm_id), category, place, hours, None, ())


@pytest.fixture(scope="module")
def fallbacks() -> dict[str, AssumedHours]:
    return fallback_hours(categories(), REFERENCE)


def keys_of(data: Any) -> set[str]:
    """Toutes les clés d'une structure JSON imbriquée."""
    if isinstance(data, dict):
        return set(data) | {k for value in data.values() for k in keys_of(value)}
    if isinstance(data, list):
        return {k for value in data for k in keys_of(value)}
    return set()


# ---------------------------------------------------------------------------
# Replis des catégories
# ---------------------------------------------------------------------------


def test_les_neuf_replis_reels_sont_interpretes(fallbacks: dict[str, AssumedHours]) -> None:
    assert set(fallbacks) == set(EXPECTED_FALLBACKS) == set(categories().codes)
    for code, (raw, start, end) in EXPECTED_FALLBACKS.items():
        assumed = fallbacks[code]
        assert (assumed.status, assumed.origin, assumed.raw) == ("present", "assumed", raw)
        assert assumed.source == CATEGORIES_SOURCE == "etl/config/categories.yaml"
        assert list(assumed.weekly or {}) == list(DAYS), code
        for day in DAYS:
            assert (assumed.weekly or {})[day] == [{"start": start, "end": end, "state": "open"}]


def test_repli_24_7(fallbacks: dict[str, AssumedHours]) -> None:
    assumed = fallbacks["square_viewpoint"]
    assert assumed.is_24_7 is True
    assert assumed.to_dict()["value"]["is_24_7"] is True
    assert all(not fallbacks[code].is_24_7 for code in fallbacks if code != "square_viewpoint")


def test_repli_au_format_hebdomadaire_e4(fallbacks: dict[str, AssumedHours]) -> None:
    """Même module et même format que hours/places_hours.json (weekly de HoursAnalysis)."""
    from app.domain.opening_hours.analyzer import analyze

    expected = analyze("Mo-Su 09:00-18:00", reference=REFERENCE).to_dict()["weekly"]
    assert fallbacks["museum"].weekly == expected


@pytest.mark.parametrize(
    ("raw", "message"),
    [
        ("foo", "non interprétable sans correction"),  # invalid_syntax
        ("Mo-Su", "non interprétable sans correction"),  # jours sans heures : uninterpretable
        ("Mo-Su 18:00+", "non interprétable sans correction"),  # parsed_with_corrections
        ("Jun-Aug Mo-Su 09:00-18:00", "pas de grille hebdomadaire stable"),
        ("off", "toujours fermé ou sans heure de fermeture"),
    ],
)
def test_repli_invalide_bloque(raw: str, message: str) -> None:
    with pytest.raises(EnrichHoursError) as error:
        fallback_hours(categories_with({"museum": raw}), REFERENCE)
    assert "« museum »" in str(error.value)
    assert message in str(error.value)


def test_tous_les_replis_invalides_sont_signales_ensemble() -> None:
    config = categories_with({"museum": "foo", "cafe": "off"})
    with pytest.raises(EnrichHoursError) as error:
        fallback_hours(config, REFERENCE)
    assert "« museum »" in str(error.value)
    assert "« cafe »" in str(error.value)


def test_compute_hours_bloque_sur_un_repli_invalide(tmp_path: Path) -> None:
    write_inputs(tmp_path, consistent_documents())
    inputs = load_inputs(tmp_path)
    with pytest.raises(EnrichHoursError, match="repli"):
        compute_hours(inputs, categories_with({"restaurant": "Mo-Su"}))


# ---------------------------------------------------------------------------
# Application selon le statut E4
# ---------------------------------------------------------------------------


def test_unknown_recoit_le_repli_de_sa_categorie(fallbacks: dict[str, AssumedHours]) -> None:
    place = joined("monument")
    result = place_hours(place, fallbacks)
    assert result.assumed_opening_hours is fallbacks["monument"]
    assert result.warnings == ()
    data = result.to_dict()["assumed_opening_hours"]
    assert data["origin"] == "assumed"
    assert data["observed_at"] is None
    assert data["value"]["raw"] == "Mo-Su 09:00-17:00"
    assert "hypothèse" in data["basis"]


@pytest.mark.parametrize(
    "record",
    [
        {"weekly": {d: [{"start": "10:00", "end": "17:00", "state": "open"}] for d in DAYS}},
        {"weekly": None, "weekly_variable": True},  # pas de grille exploitable
        {"weekly": {d: [] for d in DAYS}, "always_closed": True},
        {"weekly": None, "open_end": True},
    ],
    ids=["grille", "sans-grille", "toujours-ferme", "sans-fin"],
)
def test_osm_parsed_sans_hypothese(
    fallbacks: dict[str, AssumedHours], record: dict[str, Any]
) -> None:
    place = joined("museum", "parsed", "Mo-Su 10:00-17:00", **record)
    before = copy.deepcopy(dict(place.hours))
    result = place_hours(place, fallbacks)
    assumed = result.assumed_opening_hours
    assert (assumed.status, assumed.origin, assumed.raw, assumed.weekly) == (
        "missing",
        None,
        None,
        None,
    )
    assert result.to_dict()["assumed_opening_hours"]["value"] is None
    assert result.warnings == ()
    assert result.opening_hours.record is place.hours["opening_hours"]
    assert place.hours == before


def test_osm_parsed_avec_corrections_sans_hypothese(fallbacks: dict[str, AssumedHours]) -> None:
    place = joined("restaurant", "parsed_with_corrections", "Mo-Su 12:00-23:00")
    assert place_hours(place, fallbacks).assumed_opening_hours.status == "missing"


@pytest.mark.parametrize(
    ("parse_status", "raw"), [("uninterpretable", "We-Mo"), ("invalid_syntax", "foo")]
)
def test_osm_unparsed_aucun_repli(
    fallbacks: dict[str, AssumedHours], parse_status: str, raw: str
) -> None:
    place = joined("restaurant", parse_status, raw)
    result = place_hours(place, fallbacks)
    assert result.assumed_opening_hours.status == "missing"
    assert result.assumed_opening_hours.origin is None
    assert [w.code for w in result.warnings] == ["unparsed_hours_no_assumption"]
    assert repr(raw) in result.warnings[0].message
    # La valeur OSM brute reste celle d'E4, avec sa provenance.
    observed = result.to_dict()["opening_hours"]
    assert observed["record"]["raw"] == raw
    assert observed["record"]["hours_status"] == "osm_unparsed"
    assert observed["origin"] == "osm"


def test_categorie_inconnue(fallbacks: dict[str, AssumedHours]) -> None:
    result = place_hours(joined("zoo"), fallbacks)
    assert result.assumed_opening_hours.status == "missing"
    assert [w.code for w in result.warnings] == ["unknown_category"]
    assert "zoo" in result.warnings[0].message


def test_categorie_manquante_dans_la_configuration() -> None:
    fallbacks = fallback_hours(categories_with(drop="cafe"), REFERENCE)
    assert "cafe" not in fallbacks
    result = place_hours(joined("cafe"), fallbacks)
    assert result.assumed_opening_hours.status == "missing"
    assert [w.code for w in result.warnings] == ["unknown_category"]
    # Une catégorie inconnue ne gêne pas un lieu dont les horaires OSM sont interprétés.
    parsed = place_hours(joined("cafe", "parsed", "Mo-Su 08:00-20:00"), fallbacks)
    assert parsed.warnings == ()


def test_hours_status_inconnu_bloque(fallbacks: dict[str, AssumedHours]) -> None:
    place = joined("museum", "parsed", "Mo-Su 10:00-17:00", hours_status="osm_guess")
    with pytest.raises(EnrichHoursError, match="osm_guess"):
        place_hours(place, fallbacks)


# ---------------------------------------------------------------------------
# Horaires observés : E4 intact et provenance
# ---------------------------------------------------------------------------


def test_horaires_observes_osm_avec_observed_at() -> None:
    place = joined("museum", "parsed", "Mo-Su 10:00-17:00")
    observed = observed_hours(place)
    assert observed.origin == "osm"
    assert observed.source == pid(1)
    assert observed.observed_at == LATER_AS_OF  # date des données la plus récente
    assert observed.to_dict()["observed_at"] == LATER_AS_OF


def test_horaires_inconnus_sans_origine() -> None:
    observed = observed_hours(joined("museum"))
    assert (observed.origin, observed.source, observed.observed_at) == (None, None, None)
    assert observed.record["hours_status"] == "unknown"


def test_enregistrement_e4_conserve_a_l_identique() -> None:
    place = joined("museum", "parsed", "Mo-Su 10:00-17:00", corrections=["x"], comments=["y"])
    record = copy.deepcopy(dict(place.hours["opening_hours"]))
    data = observed_hours(place).to_dict()
    assert data["record"] == record
    assert set(data) == {"record", "origin", "basis", "source", "observed_at"}
    data["record"]["raw"] = "modifié"  # la sortie est une copie : l'entrée reste intacte
    assert place.hours["opening_hours"] == record


@pytest.mark.parametrize(
    ("parse_status", "attribute_present"), [("parsed", False), ("missing", True)]
)
def test_statut_e4_incoherent_avec_le_tag(parse_status: str, attribute_present: bool) -> None:
    place = joined("museum", parse_status, "Mo-Su 10:00-17:00")
    place.hours["source_attribute"] = (
        source_attribute() if attribute_present else {"tag": None, "status": "missing"}
    )
    with pytest.raises(EnrichHoursError, match="incohérent"):
        observed_hours(place)


def test_provenance_osm_absente_bloque() -> None:
    place = joined("museum", "parsed", "Mo-Su 10:00-17:00")
    del place.hours["source_attribute"]["provenance"]["collections"]
    with pytest.raises(EnrichHoursError, match="provenance OSM absente"):
        observed_hours(place)


# ---------------------------------------------------------------------------
# Une hypothèse n'est jamais présentée comme un horaire OSM
# ---------------------------------------------------------------------------


def test_assumed_hours_sans_hours_status_ni_parse_status(
    fallbacks: dict[str, AssumedHours],
) -> None:
    fields = {field.name for field in dataclasses.fields(AssumedHours)}
    assert not fields & FORBIDDEN_KEYS
    for assumed in fallbacks.values():
        data = assumed.to_dict()
        assert not keys_of(data) & FORBIDDEN_KEYS
        assert "osm_parsed" not in json.dumps(data)
        assert data["origin"] == "assumed"


def test_invariants_assumed_hours() -> None:
    weekly = {"mo": [{"start": "09:00", "end": "18:00", "state": "open"}]}
    with pytest.raises(ValueError, match="exigent"):
        AssumedHours("present", None, "Mo 09:00-18:00", weekly, False, "b", CATEGORIES_SOURCE)
    with pytest.raises(ValueError, match="exigent"):
        AssumedHours("present", "assumed", "Mo 09:00-18:00", weekly, False, "b", None)
    with pytest.raises(ValueError, match="manquants"):
        AssumedHours("missing", "assumed", None, None, False, "b", None)
    with pytest.raises(ValueError, match="manquants"):
        AssumedHours("missing", None, None, None, True, "b", None)
    with pytest.raises(ValueError, match="statut inconnu"):
        AssumedHours("estimated", None, None, None, False, "b", None)  # type: ignore[arg-type]


def test_invariants_observed_hours() -> None:
    with pytest.raises(ValueError, match="source"):
        ObservedHours({}, "osm", "b", None, OSM_AS_OF)
    with pytest.raises(ValueError, match="ni source"):
        ObservedHours({}, None, "b", pid(1), None)


def test_structures_immuables(fallbacks: dict[str, AssumedHours]) -> None:
    with pytest.raises(dataclasses.FrozenInstanceError):
        fallbacks["museum"].origin = None  # type: ignore[misc]
    result = place_hours(joined("museum"), fallbacks)
    with pytest.raises(dataclasses.FrozenInstanceError):
        result.warnings = ()  # type: ignore[misc]
    # Le repli partagé ne peut pas être altéré par l'intermédiaire d'une sortie.
    result.to_dict()["assumed_opening_hours"]["value"]["weekly"]["mo"].clear()
    assert fallbacks["museum"].weekly and fallbacks["museum"].weekly["mo"]


# ---------------------------------------------------------------------------
# compute_hours : déterminisme et intégrité des entrées
# ---------------------------------------------------------------------------


def consistent_documents() -> dict[str, dict[str, Any]]:
    """Jeu partagé de E5.1, complété de la provenance E4 des tags opening_hours présents."""
    documents = sample_documents()
    for record in documents["places_hours"]["places"]:
        if record["opening_hours"]["hours_status"] != "unknown":
            osm_type, osm_id = record["place_id"].removeprefix("osm:").split("/")
            record["source_attribute"] = source_attribute(int(osm_id))
            record["source_attribute"]["provenance"]["source"] = record["place_id"]
    return documents


def test_compute_hours_sur_le_jeu_partage(tmp_path: Path) -> None:
    write_inputs(tmp_path, consistent_documents())
    inputs = load_inputs(tmp_path)
    results = compute_hours(inputs, categories())
    assert [r.place_id for r in results] == list(inputs.place_ids())
    by_id = {r.place_id: r for r in results}
    # node/1 et node/4 : osm_parsed ; node/3 : osm_unparsed ; node/2 et way/5 : unknown.
    assert by_id[pid(1)].assumed_opening_hours.status == "missing"
    assert by_id[pid(4)].assumed_opening_hours.status == "missing"
    assert [w.code for w in by_id[pid(3)].warnings] == ["unparsed_hours_no_assumption"]
    assert by_id[pid(2)].assumed_opening_hours.raw == "Mo-Su 12:00-23:00"
    assert by_id[pid(5, "way")].assumed_opening_hours.raw == "Mo-Su 09:00-17:00"
    assert all(isinstance(r, PlaceHours) for r in results)


def test_compute_hours_deterministe(tmp_path: Path) -> None:
    write_inputs(tmp_path, consistent_documents())
    first = [r.to_dict() for r in compute_hours(load_inputs(tmp_path), categories())]
    second = [r.to_dict() for r in compute_hours(load_inputs(tmp_path), categories())]
    dump = json.dumps(first, ensure_ascii=False, sort_keys=True)
    assert dump == json.dumps(second, ensure_ascii=False, sort_keys=True)
    assert first == second


def test_compute_hours_ne_modifie_ni_les_objets_ni_les_fichiers(tmp_path: Path) -> None:
    paths = write_inputs(tmp_path, consistent_documents())
    digests = {role: hashlib.sha256(p.read_bytes()).hexdigest() for role, p in paths.items()}
    inputs = load_inputs(tmp_path)
    snapshot = [(copy.deepcopy(dict(p.place)), copy.deepcopy(dict(p.hours))) for p in inputs.places]
    for result in compute_hours(inputs, categories()):
        result.to_dict()
    assert [(dict(p.place), dict(p.hours)) for p in inputs.places] == snapshot
    assert {r: hashlib.sha256(p.read_bytes()).hexdigest() for r, p in paths.items()} == digests


def test_date_de_reference_tiree_des_donnees(tmp_path: Path) -> None:
    documents = consistent_documents()
    for place in documents["clean_places"]["places"]:
        for source in place["sources"]:
            for batch in source["batches"]:
                batch["osm_data_as_of"] = None
    write_inputs(tmp_path, documents)
    with pytest.raises(EnrichHoursError, match="date de référence"):
        compute_hours(load_inputs(tmp_path), categories())
