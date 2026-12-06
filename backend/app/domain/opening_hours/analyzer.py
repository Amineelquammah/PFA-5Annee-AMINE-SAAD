"""Analyse d'une valeur `opening_hours` OSM : classement, corrections tracées, grille hebdomadaire.

Rien n'est inventé :
- valeur absente -> `missing` (hours_status `unknown`) ;
- syntaxe refusée -> `invalid_syntax` (`osm_unparsed`) ;
- syntaxe acceptée mais dont le sens littéral inventerait des horaires -> `uninterpretable`
  (`osm_unparsed`) : jours sans heures (`We-Mo` signifierait « 24 h/24 »), règle réduite à un
  commentaire, fin ouverte combinée à un autre modificateur ;
- sinon `parsed` / `parsed_with_corrections` (`osm_parsed` : interprétée, PAS vérifiée).

La grille hebdomadaire est calculée sur 4 semaines de référence espacées de 13 semaines (une par
saison), à partir d'une date fournie par l'appelant : jamais la date du jour (déterminisme).
Si les 4 semaines diffèrent (saisons, lever/coucher du soleil), `weekly` vaut None.

Avertissement `overnight_uncertain` : une séance de la veille qui passe minuit est coupée par une
autre règle désignant le lendemain ; la fenêtre après minuit est inconnue (voir evaluation.py).
"""

from __future__ import annotations

import re
from datetime import date, datetime, time, timedelta

import opening_hours

from app.domain.opening_hours.corrections import (
    MODIFIER,
    OPEN_END,
    apply_corrections,
    code_part,
    is_comment_only,
    split_rules,
)
from app.domain.opening_hours.evaluation import (
    TIMEZONE,
    TIMEZONE_NAME,
    Interval,
    OpenState,
    Reason,
    Schedule,
    build_library_hours,
)
from app.domain.opening_hours.schema import (
    WEEKDAY_KEYS,
    DaySlot,
    HoursAnalysis,
    ParseStatus,
    Week,
)

REFERENCE_WEEKS = 4
REFERENCE_WEEK_SPACING = timedelta(weeks=13)
WARNING_ORDER = (
    "open_end",
    "always_closed",
    "comment",
    "sun_events",
    "seasonal",
    "overnight",
    "overnight_uncertain",
)

_HAS_TIME = re.compile(r"\d{1,2}:\d{2}")
_SUN_EVENT = re.compile(r"\b(sunrise|sunset|dawn|dusk)\b")
_MONTH = re.compile(r"\b(Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)\b")
_COMMENT = re.compile(r'"([^"]*)"')
FULL_DAY: tuple[DaySlot, ...] = (("00:00", "24:00", "open"),)


# ---------------------------------------------------------------------------
# Expressions acceptées par la syntaxe mais non interprétables
# ---------------------------------------------------------------------------


def uninterpretable_reasons(expression: str) -> tuple[str, ...]:
    reasons: list[str] = []
    for rule in split_rules(expression):
        if not rule:
            continue
        if is_comment_only(rule):
            reasons.append(
                f"règle réduite à un commentaire ({rule}) : la lecture OSM stricte rendrait "
                "le lieu ouvert 24 h/24"
            )
            continue
        code = code_part(rule).strip()
        modifier = MODIFIER.search(code)
        if not (_HAS_TIME.search(code) or _SUN_EVENT.search(code) or "24/7" in code or modifier):
            reasons.append(
                f"jours sans heures ({code}) : la lecture OSM stricte signifierait "
                "« ouvert 24 h/24 » ces jours-là"
            )
        if OPEN_END.search(code) and modifier and modifier[1] != "unknown":
            reasons.append(f"fin ouverte combinée au modificateur « {modifier[1]} » ({code})")
    return tuple(reasons)


# ---------------------------------------------------------------------------
# Grille hebdomadaire
# ---------------------------------------------------------------------------


def first_monday(reference: date) -> date:
    return reference + timedelta(days=(7 - reference.weekday()) % 7)


def _offset_changes(monday: date) -> bool:
    """La semaine contient-elle un changement d'heure (ex. début ou fin du Ramadan au Maroc) ?"""
    instants = [
        datetime.combine(monday + timedelta(days=i), time(hour), tzinfo=TIMEZONE)
        for i in range(8)
        for hour in (0, 12)
    ]
    return len({instant.utcoffset() for instant in instants}) > 1


def reference_weeks(reference: date) -> list[date]:
    """Lundis des semaines de référence, une par saison, sans changement d'heure.

    Une semaine qui contient un changement d'heure ferait apparaître une heure inexistante ou
    doublée (ex. 02:00 la nuit de la fin du Ramadan) : elle est remplacée par la suivante."""
    mondays = []
    for k in range(REFERENCE_WEEKS):
        monday = first_monday(reference) + k * REFERENCE_WEEK_SPACING
        while _offset_changes(monday):
            monday += timedelta(weeks=1)
        mondays.append(monday)
    return mondays


def _day_bounds(monday: date) -> list[datetime]:
    return [
        datetime.combine(monday + timedelta(days=i), time(0), tzinfo=TIMEZONE) for i in range(8)
    ]


def week_intervals(schedule: Schedule, monday: date) -> list[Interval]:
    bounds = _day_bounds(monday)
    return schedule.intervals(bounds[0], bounds[7])


def week_slots(intervals: list[Interval], monday: date) -> Week:
    """Plages non fermées de chaque jour de la semaine, découpées à minuit (heure locale)."""
    bounds = _day_bounds(monday)
    week: Week = {}
    for index, key in enumerate(WEEKDAY_KEYS):
        day_start, day_end = bounds[index], bounds[index + 1]
        slots: list[DaySlot] = []
        for interval in intervals:
            if interval.state is OpenState.CLOSED:
                continue
            start, end = max(interval.start, day_start), min(interval.end, day_end)
            if end <= start:
                continue
            slot = (
                f"{start:%H:%M}",
                "24:00" if end == day_end else f"{end:%H:%M}",
                interval.state.value,
            )
            if slots and slots[-1][1] == slot[0] and slots[-1][2] == slot[2]:
                slots[-1] = (slots[-1][0], slot[1], slot[2])  # même état, contigu : fusion
            else:
                slots.append(slot)
        week[key] = tuple(slots)
    return week


def _carries_over(week: Week, index: int) -> bool:
    """La première plage du jour prolonge-t-elle une plage ouverte de la veille ?"""
    today = week[WEEKDAY_KEYS[index]]
    yesterday = week[WEEKDAY_KEYS[index - 1]]
    return bool(
        today
        and yesterday
        and today[0][0] == "00:00"
        and today[0][2] == "open"
        and yesterday[-1][1] == "24:00"
        and yesterday[-1][2] == "open"
    )


def has_overnight(week: Week) -> bool:
    return any(_carries_over(week, i) for i in range(7)) and not all(
        week[k] == FULL_DAY for k in WEEKDAY_KEYS
    )


def has_split_shift(week: Week) -> bool:
    for index, key in enumerate(WEEKDAY_KEYS):
        opened = [s for s in week[key] if s[2] == "open"]
        if _carries_over(week, index):
            opened = opened[1:]
        if len(opened) >= 2:
            return True
    return False


# ---------------------------------------------------------------------------
# Analyse
# ---------------------------------------------------------------------------


def _compact(message: str, limit: int = 200) -> str:
    text = " ".join(message.split())
    return text if len(text) <= limit else text[: limit - 1] + "…"


def analyze(
    raw: str | None,
    *,
    reference: date,
    coords: tuple[float, float] | None = None,
) -> HoursAnalysis:
    """Analyse la valeur OSM brute `raw` (None si le tag est absent)."""
    if raw is None:
        return HoursAnalysis(
            None, ParseStatus.MISSING, TIMEZONE_NAME, reasons=("aucun tag opening_hours",)
        )
    if not raw.strip():
        return HoursAnalysis(
            raw, ParseStatus.INVALID_SYNTAX, TIMEZONE_NAME, reasons=("valeur vide",)
        )

    evaluated, corrections = apply_corrections(raw)
    try:
        hours = build_library_hours(evaluated, coords)
    except opening_hours.ParserError as exc:
        return HoursAnalysis(
            raw,
            ParseStatus.INVALID_SYNTAX,
            TIMEZONE_NAME,
            evaluated=evaluated,
            corrections=corrections,
            reasons=(f"syntaxe refusée par la bibliothèque : {_compact(str(exc))}",),
        )

    code = code_part(evaluated)
    comments = tuple(_COMMENT.findall(evaluated))
    open_end = OPEN_END.search(code) is not None
    sun_events = _SUN_EVENT.search(code) is not None
    common = {
        "evaluated": evaluated,
        "normalized": str(hours.normalize()),
        "corrections": corrections,
        "comments": comments,
        "library_warnings": tuple(str(w) for w in hours.warnings),
        "open_end": open_end,
    }

    if reasons := uninterpretable_reasons(evaluated):
        warnings = {"open_end": open_end, "comment": bool(comments)}
        return HoursAnalysis(
            raw,
            ParseStatus.UNINTERPRETABLE,
            TIMEZONE_NAME,
            reasons=reasons,
            warnings=tuple(w for w in WARNING_ORDER if warnings.get(w)),
            **common,
        )

    schedule = Schedule(evaluated, open_end=open_end, coords=coords)
    mondays = reference_weeks(reference)
    week_ivs = [week_intervals(schedule, monday) for monday in mondays]
    weeks = [week_slots(ivs, monday) for ivs, monday in zip(week_ivs, mondays, strict=True)]
    overnight_uncertain = any(
        iv.reason is Reason.OVERNIGHT_OVERRIDE for ivs in week_ivs for iv in ivs
    )
    variable = any(week != weeks[0] for week in weeks[1:])
    always_closed = all(not any(week.values()) for week in weeks)
    is_24_7 = all(week[k] == FULL_DAY for week in weeks for k in WEEKDAY_KEYS)
    flags = {
        "open_end": open_end,
        "always_closed": always_closed,
        "comment": bool(comments),
        "sun_events": sun_events,
        "seasonal": variable and (bool(_MONTH.search(code)) or not sun_events),
        "overnight": any(has_overnight(week) for week in weeks),
        "overnight_uncertain": overnight_uncertain,
    }
    return HoursAnalysis(
        raw,
        ParseStatus.PARSED_WITH_CORRECTIONS if corrections else ParseStatus.PARSED,
        TIMEZONE_NAME,
        warnings=tuple(w for w in WARNING_ORDER if flags[w]),
        weekly=None if variable else weeks[0],
        weekly_variable=variable,
        is_24_7=is_24_7,
        always_closed=always_closed,
        split_shift=any(has_split_shift(week) for week in weeks),
        **common,
    )
