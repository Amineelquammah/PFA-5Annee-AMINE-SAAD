"""E5.2 : coût et durée de visite avec provenance (docs/adr/006, D6)."""

from __future__ import annotations

import copy
import json
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest

from etl.enrich.inputs import load_inputs
from etl.enrich.schema import JoinedPlace
from etl.enrich.values import (
    CATEGORIES_SOURCE,
    EnrichValueError,
    ProvenancedValue,
    compute_values,
    cost_value,
    duration_value,
    parse_charge,
    place_values,
)
from etl.settings import CategoriesConfig
from tests.unit.enrich_helpers import OSM_AS_OF, RUN_ID, clean_place, pid, write_inputs
from tests.unit.transform_helpers import default_config

LATER_AS_OF = "2026-12-06T12:30:00Z"


def categories() -> CategoriesConfig:
    return default_config().categories


def osm_attribute(tag: str, raw: str, osm_id: int = 1, status: str = "present") -> dict[str, Any]:
    """Attribut au format de clean/places.json (E3)."""
    return {
        "tag": tag,
        "value": raw if status == "present" else None,
        "raw": raw,
        "status": status,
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
    *,
    fee: str | None = None,
    charge: str | None = None,
    fee_status: str = "present",
    charge_status: str = "present",
) -> JoinedPlace:
    place = clean_place(1, category=category)
    if fee is not None:
        place["attributes"]["fee"] = osm_attribute("fee", fee, status=fee_status)
    if charge is not None:
        place["attributes"]["charge"] = osm_attribute("charge", charge, status=charge_status)
    return JoinedPlace(pid(1), category, place, {}, None, ())


def cost(place: JoinedPlace) -> tuple[ProvenancedValue, list[str]]:
    value, warnings = cost_value(place, categories())
    return value, [w.code for w in warnings]


# ---------------------------------------------------------------------------
# parse_charge
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("raw", "amount"),
    [
        ("Dh 100", "100.00"),
        ("100 MAD", "100.00"),
        ("100MAD", "100.00"),
        ("mad 70", "70.00"),
        ("12,50 dh", "12.50"),
        ("12.5 DHS", "12.50"),
        ("30 dirhams", "30.00"),
        ("1 Dirham", "1.00"),
        ("50 درهم", "50.00"),
        ("0 MAD", "0.00"),
        ("  Dh 100  ", "100.00"),
    ],
)
def test_usable_charges_are_parsed_into_decimal(raw: str, amount: str) -> None:
    assert parse_charge(raw) == Decimal(amount)


@pytest.mark.parametrize(
    "raw",
    [
        "100",  # sans devise
        "10 EUR",  # autre devise : aucune conversion
        "€10",
        "10 €",
        "50-100 MAD",  # fourchette
        "adultes 70 MAD, enfants 30 MAD",  # plusieurs tarifs
        "Dh 100 MAD",  # devise citée deux fois
        "100 MAD par personne",
        "1 000 MAD",  # séparateur de milliers : ambigu
        "12,505 MAD",  # plus de deux décimales
        "gratuit",
        "",
    ],
)
def test_unusable_charges_are_refused(raw: str) -> None:
    assert parse_charge(raw) is None


# ---------------------------------------------------------------------------
# Coût : règles de l'ADR 006, D6
# ---------------------------------------------------------------------------


def test_fee_no_gives_free_entry_from_osm() -> None:
    value, warnings = cost(joined(fee="no"))

    assert value.value == Decimal("0.00")
    assert (value.status, value.origin) == ("present", "osm")
    assert value.basis == "tag fee=no (entrée gratuite)"
    assert value.source == pid(1)
    assert value.observed_at == LATER_AS_OF  # date des données la plus récente
    assert warnings == []


def test_usable_charge_wins_over_fee_yes() -> None:
    # Cas réel du palais Bahia : fee=yes et charge=Dh 100.
    value, warnings = cost(joined("monument", fee="yes", charge="Dh 100"))

    assert value.value == Decimal("100.00")
    assert (value.status, value.origin) == ("present", "osm")
    assert value.basis == "tag charge=Dh 100"
    assert (value.source, value.observed_at) == (pid(1), LATER_AS_OF)
    assert warnings == []


def test_usable_charge_without_fee() -> None:
    value, warnings = cost(joined(charge="12,50 MAD"))
    assert (value.value, value.origin) == (Decimal("12.50"), "osm")
    assert warnings == []


def test_fee_yes_without_amount_uses_the_category_estimate() -> None:
    value, warnings = cost(joined("hammam_spa", fee="yes"))

    assert value.value == Decimal("200.00")
    assert (value.status, value.origin) == ("present", "estimated")
    assert value.basis.startswith("payant (fee=yes), montant inconnu ; défaut de la catégorie")
    assert "pas un prix officiel" in value.basis
    assert (value.source, value.observed_at) == (CATEGORIES_SOURCE, None)
    assert warnings == []


@pytest.mark.parametrize(
    "category", ["garden_park", "religious_site", "square_viewpoint", "souk_craft"]
)
def test_fee_yes_with_zero_category_estimate_is_kept_and_flagged(category: str) -> None:
    # Cas réels : jardin Majorelle et Jardin Secret (fee=yes, défaut garden_park = 0 MAD).
    value, warnings = cost_value(joined(category, fee="yes"), categories())

    assert value.value == Decimal("0.00")  # aucun montant inventé
    assert (value.status, value.origin) == ("present", "estimated")
    assert value.basis.startswith("payant (fee=yes), montant inconnu ; défaut de la catégorie")
    assert [w.code for w in warnings] == ["fee_yes_zero_estimate"]
    assert f"catégorie {category} vaut 0 MAD" in warnings[0].message


def test_fee_yes_with_unusable_charge_and_zero_estimate_keeps_both_warnings() -> None:
    value, warnings = cost(joined("garden_park", fee="yes", charge="10 EUR"))
    assert (value.value, value.origin) == (Decimal("0.00"), "estimated")
    assert warnings == ["charge_unusable", "fee_yes_zero_estimate"]


@pytest.mark.parametrize(
    ("fee", "charge"),
    [
        (None, None),  # aucun tag : le défaut nul n'est pas contradictoire
        ("no", None),  # gratuit d'après OSM
        ("yes", "0 MAD"),  # montant OSM explicite
        ("donation", None),  # valeur non interprétée : pas de fee=yes
    ],
)
def test_zero_estimate_is_not_flagged_without_fee_yes_and_estimate(
    fee: str | None, charge: str | None
) -> None:
    _, warnings = cost(joined("garden_park", fee=fee, charge=charge))
    assert "fee_yes_zero_estimate" not in warnings


def test_fee_yes_with_unknown_category_is_not_flagged_as_zero() -> None:
    _, warnings = cost(joined("zoo", fee="yes"))
    assert warnings == ["unknown_category"]


@pytest.mark.parametrize(
    ("category", "amount"),
    [
        ("museum", "50"),
        ("religious_site", "0"),
        ("hammam_spa", "200"),
        ("monument", "70"),
        ("garden_park", "0"),
        ("square_viewpoint", "0"),
        ("souk_craft", "0"),
        ("restaurant", "150"),
        ("cafe", "40"),
    ],
)
def test_no_cost_tag_uses_the_category_estimate(category: str, amount: str) -> None:
    value, warnings = cost(joined(category))

    assert value.value == Decimal(amount)
    assert value.origin == "estimated"
    assert value.basis.startswith("aucun tag de coût OSM exploitable ; défaut de la catégorie")
    assert warnings == []


def test_unknown_category_gives_missing_cost_with_warning() -> None:
    value, warnings = cost(joined("zoo", fee="yes"))

    assert (value.value, value.status, value.origin) == (None, "missing", None)
    assert (value.source, value.observed_at) == (None, None)
    assert "aucun défaut pour la catégorie « zoo »" in value.basis
    assert warnings == ["unknown_category"]


def test_unknown_category_still_keeps_osm_values() -> None:
    value, warnings = cost(joined("zoo", fee="no"))
    assert (value.value, value.origin) == (Decimal("0.00"), "osm")
    assert warnings == ["unknown_category"]


# ---------------------------------------------------------------------------
# Coût : cas limites validés
# ---------------------------------------------------------------------------


def test_fee_no_with_positive_charge_is_a_conflict() -> None:
    value, warnings = cost(joined(fee="no", charge="Dh 100"))

    assert (value.value, value.origin) == (Decimal("50.00"), "estimated")
    assert value.basis.startswith("conflit entre fee=no et charge ; défaut de la catégorie")
    assert warnings == ["fee_charge_conflict"]


def test_fee_no_with_zero_charge_is_not_a_conflict() -> None:
    value, warnings = cost(joined(fee="no", charge="0 MAD"))

    assert (value.value, value.origin) == (Decimal("0.00"), "osm")
    assert value.basis == "tag charge=0 MAD (cohérent avec fee=no)"
    assert warnings == []


def test_fee_no_with_unusable_charge_applies_fee_no_and_warns() -> None:
    value, warnings = cost(joined(fee="no", charge="10 EUR"))

    assert (value.value, value.origin) == (Decimal("0.00"), "osm")
    assert value.basis == "tag fee=no (entrée gratuite)"
    assert warnings == ["charge_unusable"]


def test_fee_yes_with_unusable_charge_uses_the_estimate_and_warns() -> None:
    value, warnings = cost(joined(fee="yes", charge="50-100 MAD"))
    assert (value.value, value.origin) == (Decimal("50.00"), "estimated")
    assert warnings == ["charge_unusable"]


def test_invalid_charge_attribute_is_not_used() -> None:
    value, warnings = cost(joined(charge="Dh 100", charge_status="invalid"))
    assert value.origin == "estimated"
    assert warnings == ["charge_unusable"]


@pytest.mark.parametrize("fee", ["donation", "conditional", "unknown"])
def test_unrecognized_fee_value_is_ignored_with_warning(fee: str) -> None:
    value, warnings = cost(joined(fee=fee))

    assert value.origin == "estimated"
    assert value.basis.startswith("aucun tag de coût OSM exploitable")
    assert warnings == ["fee_unrecognized"]


def test_fee_value_is_read_case_insensitively() -> None:
    assert cost(joined(fee=" No "))[0].origin == "osm"
    assert cost(joined(fee="YES"))[0].origin == "estimated"


def test_invalid_fee_attribute_is_ignored_with_warning() -> None:
    value, warnings = cost(joined(fee="no", fee_status="invalid"))
    assert value.origin == "estimated"
    assert warnings == ["fee_invalid"]


def test_divergent_alternatives_are_reported() -> None:
    place = joined(fee="no")
    place.place["attributes"]["fee"]["alternatives"] = [{"raw": "yes", "status": "present"}]

    value, warnings = cost(place)

    assert value.origin == "osm"  # valeur retenue par E3
    assert warnings == ["conflicting_alternatives"]


def test_osm_value_without_provenance_is_an_error() -> None:
    place = joined(fee="no")
    place.place["attributes"]["fee"]["provenance"] = {"origin": "osm"}
    with pytest.raises(EnrichValueError, match="provenance OSM absente"):
        cost(place)


# ---------------------------------------------------------------------------
# Durée
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("category", "minutes"),
    [("museum", 60), ("hammam_spa", 90), ("restaurant", 75), ("cafe", 40), ("souk_craft", 60)],
)
def test_duration_is_always_the_category_estimate(category: str, minutes: int) -> None:
    value = duration_value(joined(category, fee="no", charge="0 MAD"), categories())

    assert value.value == minutes
    assert (value.status, value.origin) == ("present", "estimated")
    assert value.basis == (
        f"aucun tag OSM de durée ; défaut de la catégorie {category} (estimation)"
    )
    assert (value.source, value.observed_at) == (CATEGORIES_SOURCE, None)


def test_unknown_category_gives_missing_duration() -> None:
    value = duration_value(joined("zoo"), categories())
    assert (value.value, value.status, value.origin) == (None, "missing", None)


# ---------------------------------------------------------------------------
# Invariants de provenance et sérialisation
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "kwargs",
    [
        {"value": None, "status": "present", "origin": "estimated"},
        {"value": 1, "status": "present", "origin": None},
        {"value": 1, "status": "present", "origin": "guess"},
        {"value": 1, "status": "missing", "origin": None},
        {"value": None, "status": "missing", "origin": "osm"},
        {"value": 1, "status": "unknown", "origin": "osm"},
        {"value": 1, "status": "present", "origin": "osm", "source": None},
        {"value": 1, "status": "present", "origin": "osm", "observed_at": None},
    ],
)
def test_provenance_invariants_are_enforced(kwargs: dict[str, Any]) -> None:
    fields = {"basis": "test", "source": "osm:node/1", "observed_at": OSM_AS_OF, **kwargs}
    with pytest.raises(ValueError):
        ProvenancedValue(**fields)


def test_values_serialize_to_stable_json() -> None:
    values = place_values(joined("monument", fee="yes", charge="Dh 100"), categories())

    data = values.to_dict()

    assert data == {
        "cost_mad": {
            "value": 100,
            "status": "present",
            "origin": "osm",
            "basis": "tag charge=Dh 100",
            "source": pid(1),
            "observed_at": LATER_AS_OF,
        },
        "visit_duration_min": {
            "value": 60,
            "status": "present",
            "origin": "estimated",
            "basis": "aucun tag OSM de durée ; défaut de la catégorie monument (estimation)",
            "source": CATEGORIES_SOURCE,
            "observed_at": None,
        },
        "warnings": [],
    }
    assert json.dumps(data, ensure_ascii=False) == json.dumps(
        place_values(joined("monument", fee="yes", charge="Dh 100"), categories()).to_dict(),
        ensure_ascii=False,
    )


def test_decimal_amounts_serialize_as_numbers() -> None:
    value, _ = cost(joined(charge="12,50 MAD"))
    assert value.to_dict()["value"] == 12.5
    missing, _ = cost(joined("zoo"))
    assert missing.to_dict()["value"] is None


# ---------------------------------------------------------------------------
# Ensemble des lieux
# ---------------------------------------------------------------------------


def test_every_place_gets_values_and_inputs_are_untouched(tmp_path: Path) -> None:
    write_inputs(tmp_path)
    inputs = load_inputs(tmp_path, RUN_ID)
    before = [copy.deepcopy(dict(place.place)) for place in inputs.places]

    values = compute_values(inputs, categories())

    assert [v.place_id for v in values] == list(inputs.place_ids())
    assert [dict(place.place) for place in inputs.places] == before
    for item in values:
        for value in (item.cost_mad, item.visit_duration_min):
            assert (value.status == "present") == (value.origin is not None)
            assert value.origin in {"osm", "estimated"}
        assert item.visit_duration_min.origin == "estimated"
