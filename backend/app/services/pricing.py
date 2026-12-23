"""Statut tarifaire d'un lieu, déduit des colonnes du catalogue (fonctions pures).

L'ETL donne aux lieux sans montant OSM le coût par défaut de leur catégorie. Ce défaut n'est
jamais présenté comme un fait :
- `fee=yes` sans montant : lieu payant, tarif inconnu ; le défaut de la catégorie est ignoré ;
- défaut à 0 MAD sans tag tarifaire : tarif inconnu, et non « gratuit » ;
- défaut positif sans `fee=yes` : tarif estimé.
"""

from decimal import Decimal
from enum import StrEnum
from typing import Any

from app.models.enums import ValueOrigin

FACTUAL_ORIGINS = (ValueOrigin.OSM, ValueOrigin.MANUAL)


class CostStatus(StrEnum):
    FREE = "free"  # gratuité explicite (OSM ou vérifiée)
    PAID = "paid"  # montant réel connu
    PAID_UNKNOWN = "paid_unknown"  # payant (fee=yes), montant inconnu
    ESTIMATED = "estimated"  # défaut de la catégorie, jamais un prix officiel
    UNKNOWN = "unknown"  # aucune information fiable


def is_declared_paid(tags: dict[str, Any] | None) -> bool:
    return str((tags or {}).get("fee") or "").strip().lower() == "yes"


def pricing(
    cost: Decimal | None, origin: ValueOrigin | None, tags: dict[str, Any] | None
) -> tuple[CostStatus, Decimal | None]:
    """(statut, montant utilisable) ; le montant est nul pour PAID_UNKNOWN et UNKNOWN."""
    paid = is_declared_paid(tags)
    if cost is not None and origin in FACTUAL_ORIGINS:
        if cost > 0:
            return CostStatus.PAID, cost
        if not paid:
            return CostStatus.FREE, cost
    if paid:
        return CostStatus.PAID_UNKNOWN, None
    if cost is not None and cost > 0:
        return CostStatus.ESTIMATED, cost
    return CostStatus.UNKNOWN, None


def unpriced_paid_warning(count: int) -> str:
    """Avertissement pour un total qui ne peut pas inclure des lieux payants sans montant."""
    if count == 1:
        return "1 lieu payant sans tarif connu : non compté dans le coût total"
    return f"{count} lieux payants sans tarif connu : non comptés dans le coût total"
