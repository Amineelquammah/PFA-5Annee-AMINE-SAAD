from __future__ import annotations

import pytest

from etl.transform.names import (
    NameIssue,
    build_name,
    clean_text,
    fix_case,
    generic_reason,
    match_key,
    only_generic_words,
    similarity,
    split_scripts,
)
from etl.transform.provenance import FieldStatus

SOURCE = "osm:node/1"


# --- nettoyage -------------------------------------------------------------


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        pytest.param("  Café​  de\tFrance ", "Café de France", id="invisibles-et-espaces"),
        pytest.param("Café Atlas", "Café Atlas", id="nfc"),
        pytest.param("L’Atelier «Zen»", 'L\'Atelier "Zen"', id="apostrophes-guillemets"),
        pytest.param("Dar\x00Bellarj", "Dar Bellarj", id="caractère-de-contrôle"),
    ],
)
def test_clean_text(raw: str, expected: str) -> None:
    assert clean_text(raw) == expected


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("Bab Agnaou باب أكناو", ("Bab Agnaou", "باب أكناو")),
        ("Bab Agnaou - (باب أكناو)", ("Bab Agnaou", "باب أكناو")),
        ("Riad 72 رياض", ("Riad 72", "رياض")),
        ("Jardin Majorelle", None),
        ("مقهى الأطلس", None),
        ("123 مطعم", None),  # aucune lettre latine : pas de séparation
    ],
)
def test_split_scripts(raw: str, expected: tuple[str, str] | None) -> None:
    assert split_scripts(raw) == expected


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("DAHAB", "Dahab"),
        ("CAFE INWA", "Cafe Inwa"),
        ("KFC", "KFC"),  # sigle conservé
        ("CAFE DE FRANCE", "Cafe de France"),
        ("LE JARDIN", "Le Jardin"),
        ("L'ATELIER", "L'Atelier"),
        ("SPA ZEN", "Spa Zen"),
        ("McDonald's", "McDonald's"),  # casse mixte : inchangée
        ("Le Foundouk", "Le Foundouk"),
        ("مقهى", "مقهى"),
    ],
)
def test_fix_case_only_touches_all_caps_names(raw: str, expected: str) -> None:
    assert fix_case(raw) == expected


# --- clés de comparaison ------------------------------------------------------


def test_match_key_removes_case_accents_and_punctuation() -> None:
    assert match_key("Café des Épices !") == "cafe des epices"
    assert match_key("Bœuf & Co") == "boeuf co"


def test_match_key_normalizes_arabic() -> None:
    assert match_key("باب أكناو") == match_key("باب اكناو")
    assert match_key("مَرَّاكُش") == match_key("مراكش")
    assert match_key("مدرسة") == match_key("مدرسه")


@pytest.mark.parametrize(
    ("name", "reason"),
    [
        ("Café", "catégorie"),
        ("Musée", "catégorie"),
        ("coffee shop", "catégorie"),
        ("مقهى", "catégorie"),
        ("مراكش", "ville"),
        ("Marrakech", "ville"),
        ("شارع بمراكش", "voie"),
        ("Rue", "voie"),
        ("yes", "remplissage"),
        ("3M", "deux lettres"),
        ("+61", "deux lettres"),
    ],
)
def test_generic_names_are_invalid(name: str, reason: str) -> None:
    assert reason in (generic_reason(match_key(name)) or "")


@pytest.mark.parametrize(
    "name", ["Le Jardin", "Café de France", "Bazaar Cafe", "Jardin Majorelle", "Rue 7", "Agnaou"]
)
def test_specific_names_are_valid(name: str) -> None:
    assert generic_reason(match_key(name)) is None


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        ("Bazaar Cafe", True),
        ("Café Restaurant", True),
        ("Cafe de la Place", True),
        ("Le Jardin", False),
        ("Café de France", False),
    ],
)
def test_only_generic_words(name: str, expected: bool) -> None:
    assert only_generic_words(match_key(name)) is expected


# --- nom d'un lieu ------------------------------------------------------------


def test_no_name_tag_is_missing_not_invalid() -> None:
    issue = build_name({"amenity": "cafe"}, SOURCE)

    assert isinstance(issue, NameIssue)
    assert issue.status is FieldStatus.MISSING
    assert issue.raw is None


@pytest.mark.parametrize(
    ("tags", "detail"),
    [
        ({"name": "   "}, "vide"),
        ({"name": "Café"}, "générique"),
        ({"name": "مراكش", "name:fr": "Marrakech"}, "ville"),
    ],
)
def test_existing_but_unusable_name_is_invalid_with_raw_kept(tags: dict, detail: str) -> None:
    issue = build_name(tags, SOURCE)

    assert isinstance(issue, NameIssue)
    assert issue.status is FieldStatus.INVALID
    assert detail in issue.detail
    assert issue.raw == next(iter(tags.values()))


def test_generic_name_falls_back_on_a_specific_variant() -> None:
    name = build_name({"name": "Café", "name:fr": "Café Atlas"}, SOURCE)

    assert not isinstance(name, NameIssue)
    assert (name.display, name.display_source) == ("Café Atlas", "name:fr")


@pytest.mark.parametrize(
    ("tags", "display", "source"),
    [
        ({"name": "Dar Bellarj", "name:en": "Bellarj House"}, "Dar Bellarj", "name"),
        ({"name": "Dar Bellarj", "name:fr": "Maison Bellarj"}, "Maison Bellarj", "name:fr"),
        ({"name": "مقهى الأطلس", "name:en": "Atlas Cafe"}, "Atlas Cafe", "name:en"),
        ({"name": "مقهى الأطلس"}, "مقهى الأطلس", "name"),
        ({"name:ar": "مقهى الأطلس"}, "مقهى الأطلس", "name:ar"),
    ],
)
def test_display_name_order(tags: dict, display: str, source: str) -> None:
    name = build_name(tags, SOURCE)

    assert not isinstance(name, NameIssue)
    assert (name.display, name.display_source) == (display, source)


def test_bilingual_name_is_split_without_losing_anything() -> None:
    name = build_name({"name": "Bab Agnaou باب أكناو"}, SOURCE)

    assert not isinstance(name, NameIssue)
    assert name.display == "Bab Agnaou"
    assert name.display_source == "name(latin)"
    assert name.ar == "باب أكناو"
    assert name.original == "Bab Agnaou باب أكناو"
    assert name.variants["name"] == "Bab Agnaou باب أكناو"
    assert "séparation latin/arabe" in name.changes
    assert name.source == SOURCE


def test_explicit_arabic_tag_wins_over_split_part() -> None:
    name = build_name({"name": "Bab Agnaou باب أكناو", "name:ar": "باب اكناو"}, SOURCE)

    assert not isinstance(name, NameIssue)
    assert name.ar == "باب اكناو"


def test_case_change_is_traced_and_original_kept() -> None:
    name = build_name({"name": "CAFE INWA"}, SOURCE)

    assert not isinstance(name, NameIssue)
    assert name.display == "Cafe Inwa"
    assert name.original == "CAFE INWA"
    assert name.changes == ("casse",)


def test_variants_are_immutable() -> None:
    name = build_name({"name": "Agnaou"}, SOURCE)

    assert not isinstance(name, NameIssue)
    with pytest.raises(TypeError):
        name.variants["name"] = "x"  # type: ignore[index]


# --- similarité ---------------------------------------------------------------


def test_similarity_compares_only_same_script() -> None:
    assert similarity(["bab agnaou"], [match_key("باب أكناو")]) == 0
    assert similarity(["bab agnaou", match_key("باب أكناو")], [match_key("باب اكناو")]) == 1


def test_similarity_ignores_word_order() -> None:
    assert similarity(["le foundouk"], ["foundouk le"]) == 1


def test_core_keys_drop_generic_words() -> None:
    name = build_name({"name": "Restaurant Le Foundouk"}, SOURCE)

    assert not isinstance(name, NameIssue)
    assert name.core_keys == ("foundouk",)
    assert similarity(name.match_keys, ["foundouk"]) < 0.85
