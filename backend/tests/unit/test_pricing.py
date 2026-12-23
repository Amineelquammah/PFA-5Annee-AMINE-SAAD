"""Statut tarifaire : aucun défaut de catégorie présenté comme un prix ou une gratuité."""

from decimal import Decimal

import pytest

from app.models.enums import ValueOrigin
from app.services.pricing import CostStatus, pricing, unpriced_paid_warning

OSM, ESTIMATED, MANUAL = ValueOrigin.OSM, ValueOrigin.ESTIMATED, ValueOrigin.MANUAL


@pytest.mark.parametrize(
    ("cost", "origin", "fee", "status", "amount"),
    [
        ("0", ESTIMATED, "yes", CostStatus.PAID_UNKNOWN, None),  # Jardin Majorelle
        ("50", ESTIMATED, "yes", CostStatus.PAID_UNKNOWN, None),  # Tombeaux Saadiens
        ("50", ESTIMATED, " Yes ", CostStatus.PAID_UNKNOWN, None),
        (None, None, "yes", CostStatus.PAID_UNKNOWN, None),
        ("0", OSM, "yes", CostStatus.PAID_UNKNOWN, None),  # contradiction : jamais « gratuit »
        ("100", OSM, "yes", CostStatus.PAID, "100"),  # Palais Bahia
        ("80", MANUAL, None, CostStatus.PAID, "80"),
        ("0", OSM, "no", CostStatus.FREE, "0"),  # Dar Bellarj
        ("0", MANUAL, None, CostStatus.FREE, "0"),
        ("150", ESTIMATED, None, CostStatus.ESTIMATED, "150"),
        ("150", ESTIMATED, "no", CostStatus.ESTIMATED, "150"),  # fee=no contredit par charge
        ("0", ESTIMATED, None, CostStatus.UNKNOWN, None),
        (None, None, None, CostStatus.UNKNOWN, None),
    ],
)
def test_pricing(cost, origin, fee, status, amount) -> None:
    tags = {} if fee is None else {"fee": fee}
    result = pricing(None if cost is None else Decimal(cost), origin, tags)
    assert result == (status, None if amount is None else Decimal(amount))


def test_pricing_without_tags() -> None:
    assert pricing(None, None, None) == (CostStatus.UNKNOWN, None)


def test_unpriced_paid_warning_agrees_in_number() -> None:
    assert unpriced_paid_warning(1).startswith("1 lieu payant ")
    assert unpriced_paid_warning(3).startswith("3 lieux payants ")
