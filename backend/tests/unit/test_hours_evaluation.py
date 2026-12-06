"""Évaluation ouvert / fermé / inconnu : jamais CLOSED sans certitude."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import opening_hours
import pytest

from app.domain.opening_hours import OpenState, Reason, Schedule, opening_state
from app.domain.opening_hours.corrections import apply_corrections
from app.domain.opening_hours.evaluation import TIMEZONE, build_library_hours

OPEN, CLOSED, UNKNOWN = OpenState.OPEN, OpenState.CLOSED, OpenState.UNKNOWN
MARRAKECH = (31.63, -7.99)


def at(day: int, hour: int = 0, minute: int = 0, month: int = 12, year: int = 2026) -> datetime:
    """Heure locale de Marrakech. Le 7 décembre 2026 est un lundi."""
    return datetime(year, month, day, hour, minute, tzinfo=TIMEZONE)


def schedule(raw: str, coords: tuple[float, float] | None = None) -> Schedule:
    """Comme le pipeline : corrections, puis évaluation (fin ouverte détectée)."""
    evaluated, _ = apply_corrections(raw)
    return Schedule(evaluated, open_end="+" in evaluated, coords=coords)


def states(sched: Schedule, *moments: datetime) -> list[OpenState]:
    return [sched.state_at(m).state for m in moments]


# --- cas demandés en revue -----------------------------------------------------------


def test_midnight_end_00_00_closes_at_the_end_of_the_day() -> None:
    sched = schedule("Mo-Su 10:00-00:00")

    assert states(sched, at(7, 9, 59), at(7, 10), at(7, 23, 59), at(8, 0), at(8, 0, 30)) == [
        CLOSED, OPEN, OPEN, CLOSED, CLOSED,
    ]  # fmt: skip


def test_extended_time_26_00_runs_into_the_next_day() -> None:
    sched = schedule("11:00-26:00")

    assert states(sched, at(7, 10), at(7, 11), at(7, 23), at(8, 1, 59), at(8, 2)) == [
        CLOSED, OPEN, OPEN, OPEN, CLOSED,
    ]  # fmt: skip


def test_extended_time_carry_over_from_the_previous_day() -> None:
    assert schedule("11:00-26:00").state_at(at(7, 1)).state is OPEN  # suite de dimanche soir


def test_always_closed() -> None:
    sched = schedule("24/7 closed")

    assert set(states(sched, *(at(7) + timedelta(hours=h) for h in range(0, 24 * 7, 5)))) == {
        CLOSED
    }


def test_sunrise_sunset_depends_on_the_date_and_place() -> None:
    sched = schedule("sunrise-sunset", MARRAKECH)

    assert states(sched, at(7, 8), at(7, 8, 30), at(7, 18, 40)) == [CLOSED, OPEN, CLOSED]
    assert states(sched, at(21, 6, 40, month=6, year=2027), at(21, 20, 30, month=6, year=2027)) == [
        OPEN, OPEN,
    ]  # fmt: skip


# --- fin ouverte : l'incertitude se propage jusqu'à la prochaine ouverture connue ----------


def test_daily_open_end_is_never_closed_after_the_first_opening() -> None:
    sched = schedule("17:00+")

    moments = [at(7) + timedelta(minutes=m) for m in range(0, 7 * 24 * 60, 30)]
    assert set(states(sched, *moments)) == {UNKNOWN}
    assert sched.state_at(at(8, 3)).reason is Reason.OPEN_END  # après minuit : propagé


def test_open_end_day_transition_is_unknown_not_closed_at_midnight() -> None:
    sched = schedule("Sa 20:00+")  # samedi 12/12/2026

    assert sched.state_at(at(12, 19, 59)).state is UNKNOWN  # propagé depuis le samedi précédent
    assert sched.state_at(at(12, 20)).state is UNKNOWN
    assert sched.state_at(at(13, 0)).state is UNKNOWN  # minuit : PAS une fermeture
    assert sched.state_at(at(13, 4)).state is UNKNOWN


def test_known_opening_ends_the_uncertainty_and_known_closing_is_certain() -> None:
    sched = schedule("Mo-Fr 10:00-18:00; Sa 20:00+")  # irrégulier dans la semaine

    assert states(
        sched,
        at(12, 19),  # samedi avant l'ouverture : vendredi a fermé à 18:00 (connu)
        at(13, 3),  # dimanche nuit : fermeture du samedi inconnue
        at(14, 9, 59),  # lundi avant la prochaine ouverture connue
        at(14, 10),  # ouverture connue
        at(14, 18),  # fermeture connue : certaine
        at(15, 2),  # mardi nuit, après une fermeture connue
    ) == [CLOSED, UNKNOWN, UNKNOWN, OPEN, CLOSED, CLOSED]


def test_open_end_followed_by_a_known_session() -> None:
    sched = schedule("Fr 20:00+; Sa 10:00-14:00")

    assert states(sched, at(11, 19), at(11, 21), at(12, 9), at(12, 12), at(12, 15)) == [
        CLOSED, UNKNOWN, UNKNOWN, OPEN, CLOSED,
    ]  # fmt: skip
    # vendredi 19:00 : précédé de la séance connue du samedi précédent (fermée à 14:00)


def test_library_alone_would_invent_a_midnight_closing() -> None:
    """Garde-fou : sans la propagation, la bibliothèque renverrait CLOSED après minuit."""
    no_propagation = Schedule("17:00+ unknown", open_end=False)

    assert no_propagation.state_at(at(8, 1)).state is CLOSED
    assert schedule("17:00+").state_at(at(8, 1)).state is UNKNOWN


# --- plage qui passe minuit, coupée par une règle désignant le lendemain -------------------


def test_library_drops_the_overnight_part_when_another_rule_names_the_next_day() -> None:
    """Garde-fou : comportement de la bibliothèque seule (ordre des règles indifférent)."""
    for expression in ("Fr 20:00-02:00; Sa 10:00-12:00", "Sa 10:00-12:00; Fr 20:00-02:00"):
        library = build_library_hours(expression)
        assert library.state(at(12, 1))[0] == opening_hours.State.CLOSED
    assert schedule("Fr 20:00-02:00").state_at(at(12, 1)).state is OPEN  # règle unique : suite


@pytest.mark.parametrize(
    ("raw", "moments", "expected"),
    [
        # Réel : vendredi soir jusqu'à 03:00, samedi soir jusqu'à 03:30.
        ("Su-Fr 09:00-03:00; Sa 09:00-03:30", [at(12, 2), at(12, 3), at(13, 3, 15), at(13, 3, 30)],
         [UNKNOWN, CLOSED, UNKNOWN, CLOSED]),
        # Réel : samedi soir jusqu'à 03:00 ; la règle du dimanche coupe la suite.
        ("Mo-Sa 20:00-03:00; Su 20:00-00:00", [at(13, 2), at(13, 3), at(14, 0, 30), at(8, 2)],
         [UNKNOWN, CLOSED, CLOSED, OPEN]),
        ("Fr 20:00-02:00; Sa 10:00-12:00", [at(12, 1), at(12, 2), at(12, 11)],
         [UNKNOWN, CLOSED, OPEN]),
        ("Mo-Fr 20:00-02:00; Sa off", [at(12, 1), at(12, 3)], [UNKNOWN, CLOSED]),
        # La suite de jeudi soir est coupée par « Fr off » : inconnue. Limite documentée : la
        # bibliothèque garde la suite (samedi 00:00-02:00) d'une séance de vendredi qui n'a pas
        # lieu ; ce OPEN optimiste n'est pas corrigé (absent des données réelles).
        ("Mo-Su 20:00-02:00; Fr off", [at(11, 1), at(11, 3), at(12, 1)],
         [UNKNOWN, CLOSED, OPEN]),
        # Fin à minuit pile : rien ne passe minuit.
        ("Mo-Sa 10:00-00:00; Su 12:00-18:00", [at(13, 0, 30)], [CLOSED]),
    ],
)  # fmt: skip
def test_overnight_cut_by_another_rule_is_unknown_not_closed(
    raw: str, moments: list[datetime], expected: list[OpenState]
) -> None:
    sched = schedule(raw)

    assert states(sched, *moments) == expected
    for moment, state in zip(moments, expected, strict=True):
        if state is UNKNOWN:
            assert sched.state_at(moment).reason is Reason.OVERNIGHT_OVERRIDE


# --- jamais CLOSED pour un horaire inconnu ou non interprété ------------------------------


@pytest.mark.parametrize("status", ["unknown", "osm_unparsed", None, "autre"])
def test_unknown_or_unparsed_hours_are_always_unknown(status: str | None) -> None:
    record = {"hours_status": status, "evaluated": "24/7 closed", "open_end": False}

    for hours in range(0, 24 * 14, 7):
        assert opening_state(record, at(7) + timedelta(hours=hours)) is UNKNOWN


def test_only_parsed_or_verified_hours_are_evaluated() -> None:
    record = {"evaluated": "24/7 closed", "open_end": False}

    assert opening_state({**record, "hours_status": "osm_parsed"}, at(7, 12)) is CLOSED
    assert opening_state({**record, "hours_status": "verified"}, at(7, 12)) is CLOSED


def test_not_interpreted_reason_is_reported() -> None:
    assert Schedule(None).state_at(at(7, 12)).reason is Reason.NOT_INTERPRETED


# --- visite d'une durée donnée (optimiseur) --------------------------------------------


@pytest.mark.parametrize(
    ("raw", "start", "end", "expected"),
    [
        ("Mo-Su 09:00-18:00", at(7, 10), at(7, 12), OPEN),
        ("Mo-Su 09:00-18:00", at(7, 17), at(7, 19), CLOSED),  # ferme pendant la visite
        ("Mo-Su 09:00-18:00", at(7, 19), at(7, 20), CLOSED),
        ("17:00+", at(7, 18), at(7, 20), UNKNOWN),
        ("Fr 20:00+; Sa 10:00-14:00", at(12, 9), at(12, 11), UNKNOWN),  # inconnu puis ouvert
    ],
)
def test_open_throughout(raw: str, start: datetime, end: datetime, expected: OpenState) -> None:
    assert schedule(raw).open_throughout(start, end) is expected


# --- fuseau horaire, commentaires, pause de prière ------------------------------------


def test_naive_times_are_local_and_utc_is_converted() -> None:
    sched = schedule("Mo-Su 09:00-18:00")

    assert sched.state_at(datetime(2026, 12, 7, 9, 30)).state is OPEN
    assert sched.state_at(datetime(2026, 12, 7, 8, 30, tzinfo=UTC)).state is OPEN  # 09:30 UTC+1


def test_ramadan_time_change_is_handled() -> None:
    sched = schedule("Mo-Su 09:00-18:00")
    # Février 2027 : Ramadan, le Maroc passe à UTC+0 ; 08:30 UTC = 08:30 locale.
    assert sched.state_at(datetime(2027, 2, 20, 8, 30, tzinfo=UTC)).state is CLOSED
    assert sched.state_at(datetime(2027, 2, 20, 9, 30, tzinfo=UTC)).state is OPEN


def test_comment_is_returned_but_not_interpreted() -> None:
    sched = schedule('Mo-Su 08:00-20:00; "Ramadan 09:00-17:00"')

    result = sched.state_at(at(7, 8, 30))
    assert (result.state, result.comment) == (OPEN, "Ramadan 09:00-17:00")
    assert sched.state_at(at(7, 21)).state is CLOSED  # 08:00-20:00 ; pas 24 h/24


def test_friday_prayer_break() -> None:
    sched = schedule("Mo-Th,Sa-Su 11:30-01:30; Fr 11:30-12:10,13:05-01:30")

    assert states(sched, at(11, 12), at(11, 12, 30), at(11, 13, 5), at(11, 23)) == [
        OPEN, CLOSED, OPEN, OPEN,
    ]  # fmt: skip
    # Après minuit, la suite de la séance de la veille est coupée par l'autre règle : inconnu.
    assert states(sched, at(11, 1), at(12, 1), at(12, 2)) == [UNKNOWN, UNKNOWN, CLOSED]
    assert states(sched, at(9, 1)) == [OPEN]  # mardi -> mercredi : même règle, suite connue


def test_intervals_cover_the_window_exactly() -> None:
    sched = schedule("Mo-Fr 10:00-18:00; Sa 20:00+")
    start, end = at(9, 7, 13), at(16, 3, 41)

    intervals = sched.intervals(start, end)

    assert intervals[0].start == start and intervals[-1].end == end
    assert all(a.end == b.start for a, b in zip(intervals, intervals[1:], strict=False))
    assert all(
        (a.state, a.comment, a.reason) != (b.state, b.comment, b.reason)
        for a, b in zip(intervals, intervals[1:], strict=False)
    )


def test_empty_window_is_rejected() -> None:
    with pytest.raises(ValueError, match="postérieure"):
        schedule("24/7").intervals(at(7, 10), at(7, 10))
