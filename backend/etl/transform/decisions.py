"""Décisions humaines sur les doublons ambigus (etl/config/review_decisions.yaml).

Un doublon ambigu n'est jamais fusionné ni supprimé automatiquement : les deux lieux sont
conservés et listés dans duplicates.json. Une personne peut ensuite trancher ici :

    decisions:
      - members: [node/3498493255, node/3498492938]
        action: merge            # ou keep_separate
        reason: "même établissement, vérifié sur place"

- fichier mal formé : erreur bloquante (la commande s'arrête) ;
- décision qui cite un élément absent de la collecte ou rejeté : AVERTISSEMENT, décision non
  appliquée (une nouvelle collecte peut légitimement ne plus contenir un élément supprimé d'OSM).
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Literal

import yaml
from pydantic import Field, ValidationError, field_validator, model_validator

from etl.settings import ConfigError, FrozenModel

REVIEW_DECISIONS_FILE = "review_decisions.yaml"
MEMBER_PATTERN = r"^(node|way|relation)/[1-9]\d*$"


class ReviewDecision(FrozenModel):
    members: tuple[str, ...] = Field(min_length=2)
    action: Literal["merge", "keep_separate"]
    reason: str = Field(min_length=3)

    @field_validator("members")
    @classmethod
    def _check_members(cls, members: tuple[str, ...]) -> tuple[str, ...]:
        if bad := [m for m in members if not re.match(MEMBER_PATTERN, m)]:
            raise ValueError(f"référence OSM invalide (attendu type/id, ex. node/123) : {bad}")
        if len(set(members)) != len(members):
            raise ValueError("élément cité deux fois dans la même décision")
        return tuple(sorted(members))


class ReviewDecisions(FrozenModel):
    version: Literal[1]
    decisions: tuple[ReviewDecision, ...] = ()

    @model_validator(mode="after")
    def _check_contradictions(self) -> ReviewDecisions:
        seen: dict[tuple[str, ...], str] = {}
        for decision in self.decisions:
            if decision.members in seen:
                raise ValueError(f"décision en double pour {list(decision.members)}")
            seen[decision.members] = decision.action
        return self


def load_review_decisions(path: Path) -> ReviewDecisions:
    """Fichier absent : aucune décision. Fichier mal formé : ConfigError (bloquant)."""
    if not path.is_file():
        return ReviewDecisions(version=1)
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
    except yaml.YAMLError as exc:
        raise ConfigError([f"{path.name} : YAML invalide ({' '.join(str(exc).split())})"]) from None
    if not isinstance(data, dict):
        raise ConfigError([f"{path.name} : le contenu doit être un dictionnaire YAML"])
    if data.get("decisions") is None:
        data["decisions"] = ()
    try:
        return ReviewDecisions.model_validate(data)
    except ValidationError as exc:
        messages = []
        for error in exc.errors():
            location = ".".join(str(part) for part in error["loc"]) or "(racine)"
            messages.append(
                f"{path.name} : {location} : {error['msg'].removeprefix('Value error, ')}"
            )
        raise ConfigError(messages) from None
