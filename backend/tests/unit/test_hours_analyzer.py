"""Analyse d'une valeur opening_hours : absent / invalide / non interprétable / interprété."""

from __future__ import annotations

from datetime import date

import pytest

from app.domain.opening_hours import HOURS_STATUS, ParseStatus, analyze
from app.domain.opening_hours.analyzer import reference_weeks
from app.models.enums import HoursStatus

REFERENCE = date(2026, 12, 6)
MARRAKECH = (31.63, -7.99)


def run(raw: str | None):
    return analyze(raw, reference=REFERENCE, coords=MARRAKECH)


# --- statuts ------------------------------------------------------------------------


def test_missing_hours_stay_unknown_and_nothing_is_invented() -> None:
    result = run(None)

    assert (result.parse_status, result.hours_status) == (ParseStatus.MISSING, "unknown")
    assert result.weekly is None and result.evaluated is None
    assert result.to_dict()["raw"] is None


@pytest.mark.parametrize(
    ("raw", "fragment"),
    [("   ", "valeur vide"), ("foo", "syntaxe refusée"), ("Mo-Su 10:00-", "syntaxe refusée"),
     ("Mo-Su 25:00-26:00x", "syntaxe refusée")],
)  # fmt: skip
def test_invalid_syntax_is_osm_unparsed(raw: str, fragment: str) -> None:
    result = run(raw)

    assert result.parse_status is ParseStatus.INVALID_SYNTAX
    assert result.hours_status == "osm_unparsed"
    assert fragment in result.reasons[0]
    assert result.raw == raw  # valeur brute conservée telle quelle


@pytest.mark.parametrize(
    ("raw", "fragment"),
    [
        ("We-Mo", "jours sans heures"),
        ("Mo-Fr; Sa 10:00-12:00", "jours sans heures"),
        ('"sur rendez-vous"', "commentaire"),
        ('"fermé l\'été"; Mo-Su 10:00-18:00', "commentaire"),
        ("17:00+ off", "fin ouverte"),
    ],
)
def test_uninterpretable_is_osm_unparsed(raw: str, fragment: str) -> None:
    result = run(raw)

    assert result.parse_status is ParseStatus.UNINTERPRETABLE
    assert result.hours_status == "osm_unparsed"
    assert fragment in " ".join(result.reasons)
    assert result.weekly is None


def test_hours_status_values_match_the_database_enum() -> None:
    assert set(HOURS_STATUS.values()) <= {s.value for s in HoursStatus}
    assert "verified" not in HOURS_STATUS.values()  # réservé à la vérification manuelle


# --- grille hebdomadaire --------------------------------------------------------------


def test_simple_weekly_grid() -> None:
    result = run("Tu-Su 10:00-17:30")

    assert result.parse_status is ParseStatus.PARSED and result.hours_status == "osm_parsed"
    assert result.weekly is not None
    assert result.weekly["mo"] == ()
    assert result.weekly["tu"] == (("10:00", "17:30", "open"),)
    assert result.warnings == ()
    assert result.normalized == "Tu-Su 10:00-17:30"


def test_overnight_and_split_shift() -> None:
    result = run("Mo-Th,Sa-Su 11:30-01:30; Fr 11:30-12:10,13:05-01:30")

    assert result.weekly is not None
    assert result.weekly["th"] == (("00:00", "01:30", "open"), ("11:30", "24:00", "open"))
    # Suites de la veille coupées par l'autre règle : inconnues, jamais fermées.
    assert result.weekly["fr"] == (
        ("00:00", "01:30", "unknown"),
        ("11:30", "12:10", "open"),
        ("13:05", "24:00", "open"),
    )
    assert result.weekly["sa"] == (("00:00", "01:30", "unknown"), ("11:30", "24:00", "open"))
    assert result.warnings == ("overnight", "overnight_uncertain")
    assert result.split_shift is True  # la pause de prière du vendredi


def test_overnight_alone_is_not_a_split_shift() -> None:
    result = run("Mo-Su 19:00-01:00")

    assert "overnight" in result.warnings
    assert result.split_shift is False


def test_midnight_end_is_not_overnight() -> None:
    result = run("Mo-Su 10:00-00:00")

    assert result.weekly is not None and result.weekly["mo"] == (("10:00", "24:00", "open"),)
    assert "overnight" not in result.warnings


def test_24_7_and_always_closed() -> None:
    always = run("24/7")
    closed = run("24/7 closed")

    assert (always.is_24_7, always.always_closed) == (True, False)
    assert "overnight" not in always.warnings
    assert (closed.is_24_7, closed.always_closed) == (False, True)
    assert closed.warnings == ("always_closed",)
    assert closed.hours_status == "osm_parsed"  # interprété ; E5 décidera quoi en faire


def test_seasonal_hours_have_no_single_weekly_grid() -> None:
    result = run("Oct-Apr: 08:00-17:30; May-Sep: 08:00-18:00")

    assert result.parse_status is ParseStatus.PARSED
    assert (result.weekly, result.weekly_variable) == (None, True)
    assert result.warnings == ("seasonal",)


def test_sun_events() -> None:
    result = run("sunrise-sunset")

    assert result.parse_status is ParseStatus.PARSED
    assert result.weekly is None
    assert result.warnings == ("sun_events",)


def test_open_end_grid_is_unknown_never_closed() -> None:
    result = run("Mo-Fr 10:00-18:00; Sa 20:00+")

    assert result.parse_status is ParseStatus.PARSED_WITH_CORRECTIONS
    assert result.open_end is True and "open_end" in result.warnings
    assert result.weekly is not None
    assert result.weekly["sa"] == (("20:00", "24:00", "unknown"),)
    assert result.weekly["su"] == (("00:00", "24:00", "unknown"),)
    assert result.weekly["mo"] == (("00:00", "10:00", "unknown"), ("10:00", "18:00", "open"))
    assert result.weekly["tu"] == (("10:00", "18:00", "open"),)


def test_comment_is_kept_and_corrections_are_traced() -> None:
    raw = 'Mo-Su 08:00-20:00; "Ramadan 09:00-17:00"'
    result = run(raw)

    assert result.raw == raw
    assert result.comments == ("Ramadan 09:00-17:00",)
    assert result.warnings == ("comment",)
    assert result.weekly is not None and result.weekly["mo"] == (("08:00", "20:00", "open"),)
    data = result.to_dict()
    assert data["corrections"] == [
        {"name": "detached_comment", "before": raw, "after": result.evaluated}
    ]
    assert data["weekly"]["mo"] == [{"start": "08:00", "end": "20:00", "state": "open"}]


def test_reference_weeks_avoid_clock_changes() -> None:
    weeks = reference_weeks(REFERENCE)

    assert weeks[0] == date(2026, 12, 7)
    assert weeks[1] == date(2027, 3, 15)  # la semaine du 8 mars contient la fin du Ramadan
    assert all(w.weekday() == 0 for w in weeks)


def test_clock_change_does_not_make_hours_look_seasonal() -> None:
    result = run("11:00-26:00")

    assert result.weekly_variable is False
    assert result.warnings == ("overnight",)
