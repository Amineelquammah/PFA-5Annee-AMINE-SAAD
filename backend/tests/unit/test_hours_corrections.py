"""Corrections tolérantes des horaires : appliquées seulement si l'intention est claire, tracées,
idempotentes ; la valeur brute n'est jamais modifiée."""

from __future__ import annotations

import pytest

from app.domain.opening_hours.corrections import (
    CORRECTION_NAMES,
    apply_corrections,
    detached_comment,
    open_end_unknown,
    selectorless_rules_joined,
    split_rules,
    weekday_list_spaces,
)

# --- weekday_list_spaces ----------------------------------------------------------


@pytest.mark.parametrize(
    ("before", "after"),
    [
        ("Mo, Tu, Th-Su 12:00-16:00, 19:00-23:00", "Mo,Tu,Th-Su 12:00-16:00, 19:00-23:00"),
        ("Mo, We 11:30-17:00, 19:00-22:00; Tu 11:30-16:00",
         "Mo,We 11:30-17:00, 19:00-22:00; Tu 11:30-16:00"),
        ("Mo-Th, Sa 09:00-19:00; Fr 15:00-19:00", "Mo-Th,Sa 09:00-19:00; Fr 15:00-19:00"),
        ("Mo,  Tu 10:00-12:00", "Mo,Tu 10:00-12:00"),
    ],
)  # fmt: skip
def test_weekday_list_spaces_joins_day_lists(before: str, after: str) -> None:
    assert weekday_list_spaces(before) == after


@pytest.mark.parametrize(
    "expression",
    [
        "Mo-Su 12:00-16:00, 19:00-23:00",  # virgule entre plages horaires : non concernée
        "Mo-Fr 10:00-18:00, Sa 10:00-12:00",  # précédée d'une heure, pas d'un jour
        'Mo-Su 10:00-18:00 "Mo, Tu sur réservation"',  # dans un commentaire
        "Mo,Tu 10:00-12:00",  # déjà correcte
        "Jan, Feb 10:00-12:00",  # mois : hors du périmètre validé
    ],
)
def test_weekday_list_spaces_leaves_everything_else(expression: str) -> None:
    assert weekday_list_spaces(expression) is None


# --- detached_comment -------------------------------------------------------------


def test_detached_comment_is_attached_to_the_previous_rule() -> None:
    before = 'Mo-Su 08:00-20:00; "Ramadan 09:00-17:00"'
    assert detached_comment(before) == 'Mo-Su 08:00-20:00 "Ramadan 09:00-17:00"'


@pytest.mark.parametrize(
    "expression",
    [
        '"sur rendez-vous"',  # commentaire seul, rien à quoi le rattacher
        '"fermé l\'été"; Mo-Su 10:00-18:00',  # commentaire en tête
        'Mo-Su 10:00-18:00 "été"; "Ramadan 10:00-16:00"',  # la règle précédente en a déjà un
        'Mo-Su 10:00-18:00 "été"',
        "Mo-Su 10:00-18:00; Su off",
    ],
)
def test_detached_comment_abstains_when_unclear(expression: str) -> None:
    assert detached_comment(expression) is None


def test_semicolon_inside_a_comment_does_not_split_rules() -> None:
    assert split_rules('Mo-Su 10:00-18:00 "a; b"; Su off') == ['Mo-Su 10:00-18:00 "a; b"', "Su off"]


# --- selectorless_rules_joined ----------------------------------------------------


@pytest.mark.parametrize(
    ("before", "after"),
    [
        ("12:00-15:00;19:30-23:00", "12:00-15:00,19:30-23:00"),
        ("09:00-12:30; 14:30-18:00", "09:00-12:30,14:30-18:00"),
        ("12:30-14:30; 19:30-22:30", "12:30-14:30,19:30-22:30"),
        ("12:00-15:00; 19:00-01:00", "12:00-15:00,19:00-01:00"),  # dernière plage après minuit
        ("08:00-10:00, 11:00-12:00; 14:00-16:00", "08:00-10:00,11:00-12:00,14:00-16:00"),
    ],
)
def test_selectorless_rules_joined_when_intent_is_clear(before: str, after: str) -> None:
    assert selectorless_rules_joined(before) == after


@pytest.mark.parametrize(
    "expression",
    [
        "12:00-15:00",  # une seule règle
        "Mo-Fr 12:00-15:00; 19:30-23:00",  # sélecteur de jours : la priorité OSM a un sens
        "12:00-15:00; Su 19:30-23:00",
        "Jul-Aug 10:00-12:00; 14:00-18:00",
        "19:30-23:00; 12:00-15:00",  # désordre
        "12:00-16:00; 15:00-23:00",  # chevauchement
        "12:00-15:00; 19:30-23:00 off",  # modificateur
        '12:00-15:00; "sur réservation"',  # commentaire
        "12:00-15:00; 19:30+",  # fin ouverte
        "12:00-15:00; sunset-23:00",  # événement solaire
        "10:00-15:00; 19:00-11:00",  # la dernière plage déborde sur le lendemain
    ],
)
def test_selectorless_rules_joined_abstains_when_unclear(expression: str) -> None:
    assert selectorless_rules_joined(expression) is None


# --- open_end_unknown -------------------------------------------------------------


@pytest.mark.parametrize(
    ("before", "after"),
    [
        ("17:00+", "17:00+ unknown"),
        ("Fr 20:00+", "Fr 20:00+ unknown"),
        ("Mo-Fr 10:00-18:00; Sa 20:00+", "Mo-Fr 10:00-18:00; Sa 20:00+ unknown"),
        ('Sa 20:00+ "selon affluence"', 'Sa 20:00+ unknown "selon affluence"'),
        ("10:00-14:00,18:00+", "10:00-14:00,18:00+ unknown"),
        ("sunset+", "sunset+ unknown"),
    ],
)
def test_open_end_becomes_unknown(before: str, after: str) -> None:
    assert open_end_unknown(before) == after


@pytest.mark.parametrize(
    "expression",
    ["17:00-23:00", "17:00+ unknown", "17:00+ off", 'Mo-Su 10:00-18:00 "ouvert 20:00+"'],
)
def test_open_end_unknown_abstains(expression: str) -> None:
    assert open_end_unknown(expression) is None


# --- chaîne de corrections ----------------------------------------------------------

ALL_CASES = [
    "Mo, Tu, Th-Su 12:00-16:00, 19:00-23:00",
    'Mo-Su 08:00-20:00; "Ramadan 09:00-17:00"',
    "12:00-15:00;19:30-23:00",
    "17:00+",
    'Mo, Tu 20:00+; "selon saison"',
    "Mo-Su 10:00-18:00",
    "24/7",
    "We-Mo",
]


@pytest.mark.parametrize("expression", ALL_CASES)
def test_corrections_are_idempotent(expression: str) -> None:
    corrected, _ = apply_corrections(expression)

    again, applied = apply_corrections(corrected)

    assert again == corrected
    assert applied == ()


def test_trace_records_each_step_in_order() -> None:
    raw = 'Mo, Tu 20:00+; "selon saison"'

    corrected, applied = apply_corrections(raw)

    assert [c.name for c in applied] == [
        "weekday_list_spaces",
        "detached_comment",
        "open_end_unknown",
    ]
    assert applied[0].before == raw  # la valeur brute est le point de départ de la trace
    assert all(a.after == b.before for a, b in zip(applied, applied[1:], strict=False))
    assert applied[-1].after == corrected == 'Mo,Tu 20:00+ unknown "selon saison"'
    assert applied[0].to_dict() == {
        "name": "weekday_list_spaces",
        "before": raw,
        "after": 'Mo,Tu 20:00+; "selon saison"',
    }


def test_valid_expression_is_never_corrected() -> None:
    assert apply_corrections("Mo-Sa 09:00-23:00; Su 09:00-18:00") == (
        "Mo-Sa 09:00-23:00; Su 09:00-18:00",
        (),
    )


def test_correction_names_are_the_four_validated_ones() -> None:
    assert CORRECTION_NAMES == (
        "weekday_list_spaces",
        "detached_comment",
        "selectorless_rules_joined",
        "open_end_unknown",
    )
