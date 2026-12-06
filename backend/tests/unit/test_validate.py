"""Validation d'un élément : rejets motivés, attributs (manquant / invalide), provenance."""

from __future__ import annotations

import math

import pytest

from etl.transform.provenance import FieldStatus, Origin
from etl.transform.validate import REASON_KIND, Candidate, Rejection, RejectReason
from tests.unit.transform_helpers import batch_ref, entry, place_tags, validate


def rejected(result: Candidate | Rejection) -> Rejection:
    assert isinstance(result, Rejection), result
    return result


def accepted(result: Candidate | Rejection) -> Candidate:
    assert isinstance(result, Candidate), result
    return result


# --- motifs de rejet -------------------------------------------------------------


@pytest.mark.parametrize(
    ("kwargs", "tags", "reason", "detail"),
    [
        pytest.param({"osm_type": "area"}, place_tags("cafe", "Atlas"), "malformed", "type",
                     id="type-inconnu"),
        pytest.param({"lat": None, "lon": None}, place_tags("cafe", "Atlas"), "coord_missing",
                     "aucune coordonnée", id="coordonnées-manquantes"),
        pytest.param({"lat": math.nan}, place_tags("cafe", "Atlas"), "coord_invalid", "non finies",
                     id="coordonnées-invalides"),
        pytest.param({"lat": 0.0, "lon": 0.0}, place_tags("cafe", "Atlas"), "coord_invalid",
                     "(0, 0)", id="zéro-zéro"),
        pytest.param({"lat": 31.80}, place_tags("cafe", "Atlas"), "outside_area", "hors de la zone",
                     id="hors-zone"),
        pytest.param({}, {"shop": "supermarket", "name": "Marjane"}, "not_classifiable",
                     "aucune règle", id="non-classable"),
        pytest.param({}, place_tags("restaurant", "Atlas", **{"disused:amenity": "restaurant"}),
                     "lifecycle", "disused:amenity", id="désaffecté"),
        pytest.param({}, place_tags("cafe", "Atlas", abandoned="yes"), "lifecycle",
                     "abandoned=yes", id="abandonné"),
        pytest.param({}, place_tags("garden_park", "Riad X", access="private"), "not_accessible",
                     "access=private", id="access-private"),
        pytest.param({}, place_tags("garden_park", "Riad X", access="no"), "not_accessible",
                     "access=no", id="access-no"),
        pytest.param({}, place_tags("garden_park", "Riad X", access=" Private "),
                     "not_accessible", "access=private", id="access-casse-espaces"),
        pytest.param({}, place_tags("garden_park", None), "name_missing", "aucun tag",
                     id="nom-manquant"),
        pytest.param({}, place_tags("cafe", "مراكش"), "name_invalid", "ville", id="nom-invalide"),
    ],
)  # fmt: skip
def test_rejection_reasons(kwargs: dict, tags: dict, reason: str, detail: str) -> None:
    result = rejected(validate(entry(42, tags, **kwargs)))

    assert result.reason.value == reason
    assert detail in result.detail


def test_rejection_is_recorded_with_everything_needed_to_trace_it() -> None:
    tags = place_tags("garden_park", "Jardin privé", access="no")
    result = rejected(validate(entry(7, tags, batches=(batch_ref("garden_park"),))))

    data = result.to_dict()
    assert data["ref"] == "node/7"
    assert data["reason"] == "not_accessible"
    assert data["kind"] == "excluded"
    assert data["category"] == "garden_park"
    assert data["raw_name"] == "Jardin privé"
    assert data["tags"] == tags
    assert data["batches"][0]["batch"] == "garden_park"


def test_every_reason_has_a_kind_missing_invalid_or_excluded() -> None:
    assert set(REASON_KIND) == set(RejectReason)
    assert REASON_KIND[RejectReason.NAME_MISSING] == "missing"
    assert REASON_KIND[RejectReason.NAME_INVALID] == "invalid"
    assert REASON_KIND[RejectReason.COORD_MISSING] == "missing"
    assert REASON_KIND[RejectReason.COORD_INVALID] == "invalid"
    assert set(REASON_KIND.values()) == {"missing", "invalid", "excluded"}


def test_public_access_values_are_kept() -> None:
    for access in ("yes", "customers", "permissive"):
        accepted(validate(entry(1, place_tags("garden_park", "Jardin Secret", access=access))))


# --- candidat accepté ---------------------------------------------------------------


def test_accepted_candidate() -> None:
    result = accepted(validate(entry(5, place_tags("cafe", "CAFE INWA"), lat=31.6312345678)))

    assert result.category == "cafe"
    assert result.name.display == "Cafe Inwa"
    assert result.lat == 31.6312346  # arrondi à 7 décimales
    assert result.coord_source == "node"
    assert result.warnings == ()


def test_missing_attributes_never_reject_and_are_marked_missing() -> None:
    result = accepted(validate(entry(5, place_tags("cafe", "Atlas"))))

    assert all(a.status is FieldStatus.MISSING for a in result.attributes.values())
    assert all(a.raw is None and a.value is None for a in result.attributes.values())


@pytest.mark.parametrize(
    ("tag", "raw", "attribute", "status", "value"),
    [
        ("wikidata", "Q1234", "wikidata", FieldStatus.PRESENT, "Q1234"),
        ("wikidata", "foo", "wikidata", FieldStatus.INVALID, None),
        ("website", "https://www.cafe-atlas.ma/menu", "website", FieldStatus.PRESENT,
         "https://www.cafe-atlas.ma/menu"),
        ("website", "cafe-atlas.ma", "website", FieldStatus.PRESENT, "cafe-atlas.ma"),
        ("website", "pas un site", "website", FieldStatus.INVALID, None),
        ("phone", "+212 5 24 38 95 64", "phone", FieldStatus.PRESENT, "+212 5 24 38 95 64"),
        ("phone", "+212 524 38 95 64;0661 23 45 67", "phone", FieldStatus.PRESENT,
         "+212 524 38 95 64;0661 23 45 67"),
        ("phone", "12", "phone", FieldStatus.INVALID, None),
        ("email", "contact@atlas.ma", "email", FieldStatus.PRESENT, "contact@atlas.ma"),
        ("wikipedia", "fr:Musée de Marrakech", "wikipedia", FieldStatus.PRESENT,
         "fr:Musée de Marrakech"),
        ("cuisine", "   ", "cuisine", FieldStatus.INVALID, None),
        ("opening_hours", "Mo-Su 09:00-18:00 ", "opening_hours", FieldStatus.PRESENT,
         "Mo-Su 09:00-18:00 "),  # brut, sans aucune retouche : analyse en E4
        ("opening_hours", "  ", "opening_hours", FieldStatus.INVALID, None),
    ],
)  # fmt: skip
def test_attribute_status_distinguishes_present_and_invalid(
    tag: str, raw: str, attribute: str, status: FieldStatus, value: str | None
) -> None:
    result = accepted(validate(entry(5, place_tags("cafe", "Atlas", **{tag: raw}))))

    attr = result.attributes[attribute]
    assert attr.status is status
    assert attr.value == value
    assert attr.raw == raw  # valeur d'origine toujours conservée
    assert attr.tag == tag
    if status is FieldStatus.INVALID:
        assert f"invalid_{attribute}" in result.warnings


def test_equivalent_tags_keep_the_others_as_alternatives() -> None:
    tags = place_tags("cafe", "Atlas", website="atlas.ma", **{"contact:website": "atlas.com"})
    attr = accepted(validate(entry(5, tags))).attributes["website"]

    assert (attr.tag, attr.value) == ("website", "atlas.ma")
    assert [(a.tag, a.value) for a in attr.alternatives] == [("contact:website", "atlas.com")]


def test_provenance_keeps_the_dates_of_every_batch() -> None:
    batches = (batch_ref("museum", 0), batch_ref("restaurant", 7))
    tags = {"tourism": "gallery", "amenity": "restaurant", "name": "Dar Cherifa"}
    result = accepted(validate(entry(9, tags, batches=batches)))

    assert result.category == "museum"
    assert result.other_categories == ("restaurant",)
    for attr in result.attributes.values():
        assert attr.provenance.origin is Origin.OSM
        assert attr.provenance.source == "osm:node/9"
        assert attr.provenance.collections == batches
    assert {b.retrieved_at for b in result.source.batches} == {
        "2026-12-06T09:15:00+00:00",
        "2026-12-06T09:22:00+00:00",
    }


@pytest.mark.parametrize(
    ("kwargs", "tags", "warning"),
    [
        ({"osm_type": "way"}, place_tags("cafe", "Atlas"), "approx_center"),
        ({}, place_tags("cafe", "مقهى الأطلس"), "no_latin_name"),
        ({}, place_tags("cafe", "Bazaar Cafe"), "generic_name"),
        ({"batches": (batch_ref("restaurant"),)}, place_tags("cafe", "Atlas"),
         "category_not_in_batches"),
    ],
)  # fmt: skip
def test_warnings(kwargs: dict, tags: dict, warning: str) -> None:
    assert warning in accepted(validate(entry(5, tags, **kwargs))).warnings
