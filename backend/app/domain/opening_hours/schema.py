"""Structure produite par l'analyseur pour chaque lieu (fichier places_hours.json, JSONB en base).

Champs :
- `raw`              valeur OSM d'origine, jamais modifiée (None si absente) ;
- `evaluated`        expression réellement évaluée (après corrections tracées) ;
- `normalized`       forme normalisée par la bibliothèque (lisible, même sens) ;
- `parse_status`     parsed | parsed_with_corrections | uninterpretable | invalid_syntax | missing ;
- `hours_status`     osm_parsed | osm_unparsed | unknown (`verified` : saisie manuelle, plus tard) ;
- `reasons`          pourquoi l'expression n'est pas (entièrement) interprétée ;
- `corrections`      nom, valeur avant, valeur après ;
- `warnings`         open_end, always_closed, comment, sun_events, seasonal, overnight,
                     overnight_uncertain ;
- `comments`         commentaires OSM entre guillemets, conservés sans être interprétés ;
- `weekly`           plages par jour (heures locales) si l'horaire est le même toute l'année,
                     sinon None (`weekly_variable` vaut alors True) ;
- `is_24_7`, `always_closed`, `open_end`, `timezone`.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
from typing import Any

from app.domain.opening_hours.corrections import Correction


class ParseStatus(StrEnum):
    PARSED = "parsed"
    PARSED_WITH_CORRECTIONS = "parsed_with_corrections"
    UNINTERPRETABLE = "uninterpretable"  # syntaxe valide, mais sens littéral = horaire inventé
    INVALID_SYNTAX = "invalid_syntax"  # refusée par la bibliothèque, même après corrections
    MISSING = "missing"  # aucun tag opening_hours


# Valeurs de app.models.enums.HoursStatus (non importé : le domaine ne dépend pas des modèles).
HOURS_STATUS: dict[ParseStatus, str] = {
    ParseStatus.PARSED: "osm_parsed",
    ParseStatus.PARSED_WITH_CORRECTIONS: "osm_parsed",
    ParseStatus.UNINTERPRETABLE: "osm_unparsed",
    ParseStatus.INVALID_SYNTAX: "osm_unparsed",
    ParseStatus.MISSING: "unknown",
}

WEEKDAY_KEYS = ("mo", "tu", "we", "th", "fr", "sa", "su")

# Une plage d'une journée : (début "HH:MM", fin "HH:MM" ou "24:00", état "open" | "unknown").
DaySlot = tuple[str, str, str]
Week = dict[str, tuple[DaySlot, ...]]


@dataclass(frozen=True)
class HoursAnalysis:
    raw: str | None
    parse_status: ParseStatus
    timezone: str
    evaluated: str | None = None
    normalized: str | None = None
    reasons: tuple[str, ...] = ()
    corrections: tuple[Correction, ...] = ()
    warnings: tuple[str, ...] = ()
    comments: tuple[str, ...] = ()
    library_warnings: tuple[str, ...] = ()
    weekly: Week | None = None
    weekly_variable: bool = False
    is_24_7: bool = False
    always_closed: bool = False
    open_end: bool = False
    split_shift: bool = False

    @property
    def hours_status(self) -> str:
        return HOURS_STATUS[self.parse_status]

    def to_dict(self) -> dict[str, Any]:
        weekly = None
        if self.weekly is not None:
            weekly = {
                day: [{"start": s, "end": e, "state": st} for s, e, st in slots]
                for day, slots in self.weekly.items()
            }
        return {
            "raw": self.raw,
            "evaluated": self.evaluated,
            "normalized": self.normalized,
            "parse_status": self.parse_status.value,
            "hours_status": self.hours_status,
            "reasons": list(self.reasons),
            "corrections": [c.to_dict() for c in self.corrections],
            "warnings": list(self.warnings),
            "comments": list(self.comments),
            "library_warnings": list(self.library_warnings),
            "weekly": weekly,
            "weekly_variable": self.weekly_variable,
            "is_24_7": self.is_24_7,
            "always_closed": self.always_closed,
            "open_end": self.open_end,
            "split_shift": self.split_shift,
            "timezone": self.timezone,
        }
