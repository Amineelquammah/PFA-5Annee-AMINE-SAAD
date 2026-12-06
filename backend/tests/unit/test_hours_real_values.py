"""Non-régression sur les 107 valeurs opening_hours réelles (fixture relue en revue E4)."""

from __future__ import annotations

from datetime import date, datetime, timedelta
from functools import cache
from pathlib import Path
from typing import Any

import pytest
import yaml

from app.domain.opening_hours import OpenState, Schedule, analyze, apply_corrections
from app.domain.opening_hours.evaluation import TIMEZONE

FIXTURE = Path(__file__).resolve().parents[1] / "fixtures" / "hours" / "real_values.yaml"
REFERENCE = date(2026, 12, 6)
MARRAKECH = (31.63, -7.99)


@cache
def real_values() -> tuple[dict[str, Any], ...]:
    return tuple(yaml.safe_load(FIXTURE.read_text(encoding="utf-8"))["values"])


def test_fixture_covers_every_real_value() -> None:
    values = real_values()

    assert len(values) == 107
    assert sum(v["places"] for v in values) == 149
    assert len({v["raw"] for v in values}) == 107


@pytest.mark.parametrize("value", real_values(), ids=lambda v: v["raw"])
def test_real_value_classification(value: dict[str, Any]) -> None:
    result = analyze(value["raw"], reference=REFERENCE, coords=MARRAKECH)

    assert result.parse_status.value == value["parse_status"]
    assert [c.name for c in result.corrections] == value["corrections"]
    assert list(result.warnings) == value["warnings"]
    assert result.raw == value["raw"]


def test_real_value_statistics() -> None:
    statuses = [v["parse_status"] for v in real_values() for _ in range(v["places"])]

    assert statuses.count("parsed") == 138
    assert statuses.count("parsed_with_corrections") == 10
    assert statuses.count("uninterpretable") == 1
    assert statuses.count("invalid_syntax") == 0


@pytest.mark.parametrize("value", real_values(), ids=lambda v: v["raw"])
def test_corrections_are_idempotent_on_real_values(value: dict[str, Any]) -> None:
    corrected, _ = apply_corrections(value["raw"])

    assert apply_corrections(corrected) == (corrected, ())


def test_only_the_24_7_value_is_open_round_the_clock() -> None:
    """Garde-fou contre la lecture stricte qui rendrait un lieu « ouvert 24 h/24 »."""
    round_the_clock = {
        v["raw"]
        for v in real_values()
        if analyze(v["raw"], reference=REFERENCE, coords=MARRAKECH).is_24_7
    }

    assert round_the_clock == {"24/7"}


def test_unparsed_real_values_are_never_closed() -> None:
    week = [datetime(2026, 12, 7, tzinfo=TIMEZONE) + timedelta(hours=h) for h in range(0, 168, 3)]
    for value in real_values():
        result = analyze(value["raw"], reference=REFERENCE, coords=MARRAKECH)
        if result.hours_status != "osm_unparsed":
            continue
        sched = Schedule.from_record(result.to_dict(), MARRAKECH)
        assert {sched.state_at(m).state for m in week} == {OpenState.UNKNOWN}


@pytest.mark.parametrize(
    ("raw", "moment", "strict", "corrected"),
    [
        # Lecture stricte : « Mo » seul = lundi 24 h/24.
        ("Mo, Tu, Th-Su 12:00-16:00, 19:00-23:00", (7, 3), OpenState.OPEN, OpenState.CLOSED),
        ("Mo-Th, Sa 09:00-19:00; Fr 15:00-19:00", (8, 3), OpenState.OPEN, OpenState.CLOSED),
        # Lecture stricte : la seconde règle remplace la première (midi perdu).
        ("12:00-15:00;19:30-23:00", (7, 13), OpenState.CLOSED, OpenState.OPEN),
        # Lecture stricte : la règle « commentaire seul » = 24 h/24.
        ('Mo-Su 08:00-20:00; "Ramadan 09:00-17:00"', (7, 3), OpenState.OPEN, OpenState.CLOSED),
        # Lecture de la bibliothèque : fermeture devinée à minuit.
        ("20:00+", (8, 1), OpenState.CLOSED, OpenState.UNKNOWN),
    ],
)
def test_each_correction_fixes_a_real_misreading(
    raw: str, moment: tuple[int, int], strict: OpenState, corrected: OpenState
) -> None:
    when = datetime(2026, 12, moment[0], moment[1], tzinfo=TIMEZONE)
    result = analyze(raw, reference=REFERENCE, coords=MARRAKECH)

    assert Schedule(raw).state_at(when).state is strict
    assert Schedule.from_record(result.to_dict()).state_at(when).state is corrected
