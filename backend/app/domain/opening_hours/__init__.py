"""Horaires d'ouverture OSM : corrections tracées, analyse, évaluation (ouvert / fermé / inconnu).

Utilisé par l'étape E4 du pipeline (etl/hours) et, plus tard, par l'API et l'optimiseur.
Bibliothèque d'analyse : opening-hours-py (voir docs/adr/005-interpretation-horaires.md).
"""

from app.domain.opening_hours.analyzer import analyze
from app.domain.opening_hours.corrections import CORRECTION_NAMES, Correction, apply_corrections
from app.domain.opening_hours.evaluation import (
    TIMEZONE_NAME,
    Interval,
    OpenState,
    Reason,
    Schedule,
    opening_state,
)
from app.domain.opening_hours.schema import HOURS_STATUS, HoursAnalysis, ParseStatus

__all__ = [
    "CORRECTION_NAMES",
    "HOURS_STATUS",
    "TIMEZONE_NAME",
    "Correction",
    "HoursAnalysis",
    "Interval",
    "OpenState",
    "ParseStatus",
    "Reason",
    "Schedule",
    "analyze",
    "apply_corrections",
    "opening_state",
]
