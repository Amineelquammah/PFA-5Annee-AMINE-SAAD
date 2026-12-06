"""Classification : tags OSM → catégories métier de categories.yaml.

La catégorie est RECALCULÉE à partir des tags avec les règles d'E1 (`Category.matches`) : la
configuration reste la seule source de vérité. Si plusieurs catégories correspondent, la plus
petite priorité l'emporte ; les autres sont conservées comme catégories secondaires.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass

from etl.settings import CategoriesConfig


@dataclass(frozen=True)
class Classification:
    category: str | None  # None : aucune règle ne correspond
    others: tuple[str, ...] = ()


def classify(tags: Mapping[str, str], categories: CategoriesConfig) -> Classification:
    matching = [c.code for c in categories.by_priority() if c.matches(tags)]
    if not matching:
        return Classification(None)
    return Classification(matching[0], tuple(matching[1:]))
