"""Évaluation : un lieu est-il ouvert à une date donnée ?

Règle centrale : on ne renvoie JAMAIS `CLOSED` sans certitude.
- horaires absents (`unknown`) ou non interprétables (`osm_unparsed`) -> toujours `UNKNOWN` ;
- fin ouverte (`17:00+`) : `UNKNOWN` dès l'heure d'ouverture, et l'incertitude se PROPAGE
  au-delà de minuit jusqu'à la prochaine ouverture CONNUE. La bibliothèque, elle, renverrait
  « fermé » à partir de minuit : ce serait une heure de fermeture inventée ;
- plage qui passe minuit, quand une AUTRE règle désigne le lendemain
  (`Su-Fr 09:00-03:00; Sa 09:00-03:30`) : la bibliothèque supprime la partie après minuit de la
  séance de la veille et renvoie « fermé ». La spécification OSM est ambiguë sur ce point et
  l'intention du contributeur est probablement « ouvert » : cette fenêtre est `UNKNOWN`.

Les dates naïves (sans fuseau) sont lues comme des heures locales de Marrakech. Le fuseau
`Africa/Casablanca` gère le passage de UTC+1 à UTC+0 pendant le Ramadan.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from enum import StrEnum
from typing import Any
from zoneinfo import ZoneInfo

import opening_hours

from app.domain.opening_hours.corrections import split_rules

TIMEZONE_NAME = "Africa/Casablanca"
TIMEZONE = ZoneInfo(TIMEZONE_NAME)
COUNTRY = "MA"  # calendrier des jours fériés de la bibliothèque (aucun `PH` dans les données)
# Recul utilisé pour retrouver une ouverture à fin ouverte antérieure à l'instant évalué.
OPEN_END_LOOKBACK = timedelta(days=366)
# Une plage peut aller jusqu'à 48:00 : une séance commencée la veille peut couvrir l'instant.
OVERNIGHT_LOOKBACK = timedelta(days=2)
EVALUATED_STATUSES = frozenset({"verified", "osm_parsed"})
_MINUTE = timedelta(minutes=1)


class OpenState(StrEnum):
    OPEN = "open"
    CLOSED = "closed"
    UNKNOWN = "unknown"


class Reason(StrEnum):
    EXPRESSION = "expression"  # état donné directement par l'expression OSM
    OPEN_END = "open_end"  # incertitude propagée après une ouverture sans heure de fermeture
    OVERNIGHT_OVERRIDE = "overnight_override"  # suite de la veille supprimée par une autre règle
    NOT_INTERPRETED = "not_interpreted"  # horaires absents ou non interprétables


@dataclass(frozen=True)
class Interval:
    start: datetime
    end: datetime
    state: OpenState
    comment: str = ""
    reason: Reason = Reason.EXPRESSION


def build_library_hours(
    expression: str, coords: tuple[float, float] | None = None
) -> opening_hours.OpeningHours:
    """Analyse l'expression (lève `opening_hours.ParserError` si la syntaxe est invalide)."""
    if coords is None:
        return opening_hours.OpeningHours(expression, timezone=TIMEZONE, country=COUNTRY)
    return opening_hours.OpeningHours(expression, timezone=TIMEZONE, country=COUNTRY, coords=coords)


def _library_intervals(
    hours: opening_hours.OpeningHours, start: datetime, end: datetime
) -> list[Interval]:
    return [
        Interval(a, b, OpenState(str(state)), comment)
        for a, b, state, comment in hours.intervals(start, end)
    ]


def _is_midnight(moment: datetime) -> bool:
    return (moment.hour, moment.minute, moment.second) == (0, 0, 0)


class Schedule:
    """Horaires évaluables d'un lieu. Sans expression : tout est `UNKNOWN`."""

    def __init__(
        self,
        expression: str | None,
        *,
        open_end: bool = False,
        coords: tuple[float, float] | None = None,
    ) -> None:
        self.expression = expression
        self.open_end = open_end
        self._hours = build_library_hours(expression, coords) if expression else None
        # Chaque règle évaluée seule : sert à retrouver les suites de la veille supprimées.
        self._rules: list[opening_hours.OpeningHours] = []
        rules = split_rules(expression) if expression else []
        if len(rules) > 1:
            for rule in rules:
                try:
                    self._rules.append(build_library_hours(rule, coords))
                except opening_hours.ParserError:
                    continue  # règle non autonome (ex. modificateur seul) : ignorée ici

    @classmethod
    def from_record(
        cls, record: Mapping[str, Any], coords: tuple[float, float] | None = None
    ) -> Schedule:
        """À partir d'un enregistrement produit par l'analyseur (places_hours.json / JSONB)."""
        if record.get("hours_status") not in EVALUATED_STATUSES:
            return cls(None)
        return cls(record.get("evaluated"), open_end=bool(record.get("open_end")), coords=coords)

    @staticmethod
    def localize(moment: datetime) -> datetime:
        if moment.tzinfo is None:
            return moment.replace(tzinfo=TIMEZONE)
        return moment.astimezone(TIMEZONE)

    # -- intervalles ------------------------------------------------------------------

    def _dropped_overnight(self, raw: list[Interval]) -> list[tuple[datetime, datetime]]:
        """Fenêtres après minuit où une règle prolongeait la séance de la veille, mais où
        l'expression complète renvoie « fermé »."""
        windows = []
        for before, after in zip(raw, raw[1:], strict=False):
            boundary = before.end
            if (
                before.state is OpenState.CLOSED
                or after.state is not OpenState.CLOSED
                or not _is_midnight(boundary)
            ):
                continue
            for rule in self._rules:
                a, b, state, _ = next(iter(rule.intervals(boundary - _MINUTE, after.end)))
                if state != opening_hours.State.CLOSED and b > boundary:
                    windows.append((boundary, min(b, after.end)))
        return windows

    @staticmethod
    def _mark_unknown(
        raw: list[Interval], windows: list[tuple[datetime, datetime]], reason: Reason
    ) -> list[Interval]:
        result: list[Interval] = []
        for interval in raw:
            pieces = [interval]
            if interval.state is OpenState.CLOSED:
                for w_start, w_end in windows:
                    split: list[Interval] = []
                    for piece in pieces:
                        if (
                            piece.state is not OpenState.CLOSED
                            or w_end <= piece.start
                            or (w_start >= piece.end)
                        ):
                            split.append(piece)
                            continue
                        lo, hi = max(piece.start, w_start), min(piece.end, w_end)
                        if piece.start < lo:
                            split.append(replace(piece, end=lo))
                        split.append(replace(piece, start=lo, end=hi, state=OpenState.UNKNOWN,
                                             reason=reason))  # fmt: skip
                        if hi < piece.end:
                            split.append(replace(piece, start=hi))
                    pieces = split
            result.extend(pieces)
        return result

    def _propagate_open_end(self, raw: list[Interval]) -> list[Interval]:
        result: list[Interval] = []
        last_known: OpenState | None = None  # dernier état NON fermé donné par l'expression
        for interval in raw:
            if (
                interval.state is OpenState.CLOSED
                and last_known is OpenState.UNKNOWN
                and interval.reason is Reason.EXPRESSION
            ):
                # Après une ouverture sans heure de fermeture et avant la prochaine ouverture
                # connue : le lieu peut encore être ouvert.
                interval = replace(interval, state=OpenState.UNKNOWN, reason=Reason.OPEN_END)
            elif interval.state is not OpenState.CLOSED and interval.reason is Reason.EXPRESSION:
                last_known = interval.state
            result.append(interval)
        return result

    def intervals(self, start: datetime, end: datetime) -> list[Interval]:
        """Intervalles successifs d'état constant couvrant exactement [start, end)."""
        start, end = self.localize(start), self.localize(end)
        if end <= start:
            raise ValueError("la fin doit être postérieure au début")
        if self._hours is None:
            return [Interval(start, end, OpenState.UNKNOWN, "", Reason.NOT_INTERPRETED)]

        lookback = OPEN_END_LOOKBACK if self.open_end else OVERNIGHT_LOOKBACK
        raw = _library_intervals(self._hours, start - lookback, end)
        if self._rules:
            windows = self._dropped_overnight(raw)
            raw = self._mark_unknown(raw, windows, Reason.OVERNIGHT_OVERRIDE)
        if self.open_end:
            raw = self._propagate_open_end(raw)

        result: list[Interval] = []
        for interval in raw:
            piece_start, piece_end = max(interval.start, start), min(interval.end, end)
            if piece_end <= piece_start:
                continue
            previous = result[-1] if result else None
            if previous and (previous.state, previous.comment, previous.reason) == (
                interval.state,
                interval.comment,
                interval.reason,
            ):
                result[-1] = replace(previous, end=piece_end)
            else:
                result.append(replace(interval, start=piece_start, end=piece_end))
        return result

    # -- requêtes ---------------------------------------------------------------------

    def state_at(self, moment: datetime) -> Interval:
        """État à l'instant donné (avec le commentaire OSM et la raison de l'état)."""
        moment = self.localize(moment)
        return self.intervals(moment, moment + _MINUTE)[0]

    def open_throughout(self, start: datetime, end: datetime) -> OpenState:
        """Pour une visite [start, end) :
        OPEN si ouvert tout du long ; CLOSED s'il est CERTAINEMENT fermé à un moment ;
        UNKNOWN sinon."""
        states = {interval.state for interval in self.intervals(start, end)}
        if OpenState.CLOSED in states:
            return OpenState.CLOSED
        return OpenState.OPEN if states == {OpenState.OPEN} else OpenState.UNKNOWN


def opening_state(
    record: Mapping[str, Any], moment: datetime, coords: tuple[float, float] | None = None
) -> OpenState:
    """Raccourci pour l'API : état d'un lieu à partir de son enregistrement d'horaires."""
    return Schedule.from_record(record, coords).state_at(moment).state
