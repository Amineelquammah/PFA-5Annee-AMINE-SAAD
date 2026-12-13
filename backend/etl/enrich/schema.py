"""Structures des entrées E5 : sorties E3/E4 lues, validées et rapprochées par place_id.

Ces structures ne portent aucune règle d'enrichissement, de score ou de sélection (étapes E5.2
et suivantes). Les enregistrements E3 et E4 sont conservés tels qu'ils ont été lus : ils ne
doivent pas être modifiés par les étapes suivantes, qui produisent leurs propres valeurs.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from functools import cached_property
from pathlib import Path
from typing import Any, Literal

InputRole = Literal["clean_places", "duplicates", "places_hours"]
GroupOutcome = Literal["merge", "ambiguous"]


@dataclass(frozen=True)
class InputFile:
    """Fichier d'entrée lu, avec son empreinte SHA-256 (vérifiée avant et après lecture)."""

    role: InputRole
    path: Path
    sha256: str


@dataclass(frozen=True)
class DuplicateGroup:
    """Groupe de duplicates.json (E3), membres convertis au format place_id (osm:type/id).

    - merge : membres fusionnés par E3 ; seul `primary` existe encore comme lieu, les autres
      figurent dans ses `sources` avec le rôle « merged ».
    - ambiguous : membres conservés séparément ; `primary` est None.
    `record` est le groupe d'origine, recopié tel quel (critères `pairs` compris).
    """

    group_id: str
    outcome: GroupOutcome
    members: tuple[str, ...]
    primary: str | None
    decided_by: str
    reasons: tuple[str, ...]
    record: Mapping[str, Any]


@dataclass(frozen=True)
class JoinedPlace:
    """Un lieu E3 et son enregistrement d'horaires E4, rapprochés par place_id."""

    place_id: str
    category: str
    place: Mapping[str, Any]  # enregistrement de clean/places.json, intact
    hours: Mapping[str, Any]  # enregistrement de hours/places_hours.json, intact
    merged_group_id: str | None  # groupe de fusion dont ce lieu est le lieu retenu
    ambiguous_group_ids: tuple[str, ...]  # un lieu peut appartenir à plusieurs groupes


@dataclass(frozen=True)
class EnrichInputs:
    """Entrées E5 d'une collecte : lieux triés par place_id, groupes triés par group_id."""

    run_id: str
    files: tuple[InputFile, ...]
    places: tuple[JoinedPlace, ...]
    merged_groups: tuple[DuplicateGroup, ...]
    ambiguous_groups: tuple[DuplicateGroup, ...]

    @cached_property
    def _by_id(self) -> dict[str, JoinedPlace]:
        return {place.place_id: place for place in self.places}

    def get(self, place_id: str) -> JoinedPlace:
        """Lieu par identifiant ; KeyError si absent."""
        return self._by_id[place_id]

    def place_ids(self) -> tuple[str, ...]:
        return tuple(place.place_id for place in self.places)

    def ambiguous_members(self) -> frozenset[str]:
        """Identifiants des lieux appartenant à au moins un groupe ambigu."""
        return frozenset(member for group in self.ambiguous_groups for member in group.members)
