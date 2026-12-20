"""E5.5 : décisions humaines de curation et groupes ambigus (docs/adr/006, D4).

Fichier etl/config/catalogue_decisions.yaml, distinct de review_decisions.yaml (E3) :

    version: 1
    decisions:
      - action: same_place          # plusieurs objets OSM pour un même lieu
        keep: osm:way/1205420793
        drop: [osm:node/3733264423, osm:relation/7487205]
        reason: "…"
      - action: exclude             # lieu écarté du catalogue
        place_id: osm:node/123
        reason: "…"
      - action: keep_separate       # lieux distincts malgré leur ressemblance
        members: [osm:node/1, osm:node/2]
        reason: "…"

Chargement (load_catalogue_decisions) :
- fichier absent : aucune décision ;
- YAML invalide, champ inconnu, motif vide, identifiant mal formé ou contradiction entre
  décisions : ConfigError, bloquant.
Le fichier n'est pas lu par load_etl_config() : les commandes E2 à E4 n'en dépendent pas.

Application (apply_decisions) :
- une décision dont au moins un lieu est absent de la collecte n'est PAS appliquée, même en
  partie : elle est listée comme « unmatched », avec un avertissement ;
- same_place : le lieu `keep` est conservé, les lieux `drop` sont exclus par décision ;
- exclude : le lieu est exclu par décision ;
- keep_separate : les lieux sont déclarés distincts ; les groupes ambigus qui les relient sont
  résolus et ne les relient plus ;
- un lieu exclu par décision garde intégralement ses données, ses scores et sa pertinence
  touristique (E5.4) : l'exclusion est enregistrée à part ;
- les groupes ambigus non résolus par une décision sont réunis en composantes connexes (des groupes
  qui partagent un lieu forment une seule composante). Aucun lieu n'est fusionné ni écarté ici :
  le choix d'un représentant par composante appartient à la sélection (E5.6).
Aucun auteur ni aucune date de décision ne sont inventés : seuls les champs du fichier sont tracés.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Annotated, Any, Literal

import yaml
from pydantic import AfterValidator, Field, ValidationError, field_validator, model_validator

from etl.enrich.inputs import PLACE_ID_PATTERN
from etl.enrich.relevance import TourismRelevance
from etl.enrich.schema import EnrichInputs
from etl.enrich.scoring import PlaceScores
from etl.settings import ConfigError, FrozenModel

CATALOGUE_DECISIONS_FILE = "catalogue_decisions.yaml"

DecisionAction = Literal["same_place", "exclude", "keep_separate"]
DecisionRole = Literal["keep", "drop", "exclude", "keep_separate"]
DecisionStatus = Literal["applied", "unmatched"]
GroupResolution = Literal["same_place", "keep_separate", "unresolved"]
PlaceResolution = Literal["none", "resolved_by_decision", "unresolved"]

EXCLUDING_ROLES: frozenset[str] = frozenset({"drop", "exclude"})


# ---------------------------------------------------------------------------
# Modèle du fichier
# ---------------------------------------------------------------------------


def _check_place_id(value: str) -> str:
    if not PLACE_ID_PATTERN.fullmatch(value):
        raise ValueError(
            f"identifiant invalide {value!r} (attendu osm:node/ID, osm:way/ID ou osm:relation/ID)"
        )
    return value


def _check_reason(value: str) -> str:
    if not value.strip():
        raise ValueError("motif vide : chaque décision doit être justifiée")
    return value


PlaceId = Annotated[str, AfterValidator(_check_place_id)]
Reason = Annotated[str, AfterValidator(_check_reason)]


def _unique_sorted(values: tuple[str, ...]) -> tuple[str, ...]:
    if len(set(values)) != len(values):
        raise ValueError("lieu cité deux fois dans la même décision")
    return tuple(sorted(values))


class SamePlaceDecision(FrozenModel):
    action: Literal["same_place"]
    keep: PlaceId
    drop: tuple[PlaceId, ...] = Field(min_length=1)
    reason: Reason

    @field_validator("drop")
    @classmethod
    def _check_drop(cls, drop: tuple[str, ...]) -> tuple[str, ...]:
        return _unique_sorted(drop)

    @model_validator(mode="after")
    def _keep_not_dropped(self) -> SamePlaceDecision:
        if self.keep in self.drop:
            raise ValueError(f"{self.keep} est à la fois conservé (keep) et écarté (drop)")
        return self

    @property
    def place_ids(self) -> tuple[str, ...]:
        return (self.keep, *self.drop)


class ExcludeDecision(FrozenModel):
    action: Literal["exclude"]
    place_id: PlaceId
    reason: Reason

    @property
    def place_ids(self) -> tuple[str, ...]:
        return (self.place_id,)


class KeepSeparateDecision(FrozenModel):
    action: Literal["keep_separate"]
    members: tuple[PlaceId, ...] = Field(min_length=2)
    reason: Reason

    @field_validator("members")
    @classmethod
    def _check_members(cls, members: tuple[str, ...]) -> tuple[str, ...]:
        return _unique_sorted(members)

    @property
    def place_ids(self) -> tuple[str, ...]:
        return self.members


CatalogueDecision = Annotated[
    SamePlaceDecision | ExcludeDecision | KeepSeparateDecision, Field(discriminator="action")
]


class CatalogueDecisions(FrozenModel):
    version: Literal[1]
    decisions: tuple[CatalogueDecision, ...] = ()

    @model_validator(mode="after")
    def _check_contradictions(self) -> CatalogueDecisions:
        problems: list[str] = []
        excluded_by: dict[str, int] = {}
        kept_by: dict[str, int] = {}
        separated: dict[tuple[str, ...], int] = {}
        for index, decision in enumerate(self.decisions):
            if isinstance(decision, SamePlaceDecision):
                kept_by.setdefault(decision.keep, index)
                excluding = decision.drop
            elif isinstance(decision, ExcludeDecision):
                excluding = (decision.place_id,)
            else:
                if decision.members in separated:
                    problems.append(
                        f"décisions {separated[decision.members]} et {index} : keep_separate en "
                        f"double pour {list(decision.members)}"
                    )
                separated.setdefault(decision.members, index)
                excluding = ()
            for place_id in excluding:
                if place_id in excluded_by:
                    problems.append(
                        f"décisions {excluded_by[place_id]} et {index} : {place_id} est écarté "
                        "par plusieurs décisions"
                    )
                excluded_by.setdefault(place_id, index)
        for place_id, index in sorted(kept_by.items()):
            if place_id in excluded_by:
                problems.append(
                    f"décisions {index} et {excluded_by[place_id]} : {place_id} est à la fois "
                    "conservé (keep) et écarté"
                )
        for decision in self.decisions:
            if not isinstance(decision, KeepSeparateDecision):
                continue
            for index, other in enumerate(self.decisions):
                if isinstance(other, SamePlaceDecision):
                    together = sorted(set(decision.members) & set(other.place_ids))
                    if len(together) >= 2:
                        problems.append(
                            f"décision {index} (same_place) et keep_separate : {together} sont "
                            "déclarés à la fois identiques et distincts"
                        )
        if problems:
            raise ValueError(" ; ".join(problems))
        return self


def catalogue_decisions_path(config_dir: Path) -> Path:
    return config_dir / CATALOGUE_DECISIONS_FILE


def load_catalogue_decisions(path: Path) -> CatalogueDecisions:
    """Fichier absent : aucune décision. Fichier mal formé ou contradictoire : ConfigError."""
    if not path.is_file():
        return CatalogueDecisions(version=1)
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
    except yaml.YAMLError as exc:
        raise ConfigError([f"{path.name} : YAML invalide ({' '.join(str(exc).split())})"]) from None
    if not isinstance(data, dict):
        raise ConfigError([f"{path.name} : le contenu doit être un dictionnaire YAML"])
    if "decisions" in data and data["decisions"] is None:
        data["decisions"] = ()
    try:
        return CatalogueDecisions.model_validate(data)
    except ValidationError as exc:
        messages = []
        for error in exc.errors():
            location = ".".join(str(part) for part in error["loc"]) or "(racine)"
            messages.append(
                f"{path.name} : {location} : {error['msg'].removeprefix('Value error, ')}"
            )
        raise ConfigError(messages) from None


# ---------------------------------------------------------------------------
# Résultats
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class DecisionWarning:
    code: str
    message: str

    def to_dict(self) -> dict[str, str]:
        return {"code": self.code, "message": self.message}


@dataclass(frozen=True)
class DecisionOutcome:
    """Trace d'une décision du fichier : action, lieux, motif et statut d'application."""

    index: int  # position dans le fichier (0 = première décision)
    action: DecisionAction
    place_ids: tuple[str, ...]
    reason: str
    status: DecisionStatus
    missing: tuple[str, ...]  # lieux absents de la collecte (status « unmatched »)

    def to_dict(self) -> dict[str, Any]:
        return {
            "index": self.index,
            "action": self.action,
            "place_ids": list(self.place_ids),
            "reason": self.reason,
            "status": self.status,
            "missing": list(self.missing),
        }


@dataclass(frozen=True)
class PlaceDecision:
    """Décision appliquée qui concerne un lieu, et son rôle dans cette décision."""

    decision_index: int
    action: DecisionAction
    role: DecisionRole
    reason: str

    @property
    def excludes(self) -> bool:
        return self.role in EXCLUDING_ROLES

    def to_dict(self) -> dict[str, Any]:
        return {
            "decision_index": self.decision_index,
            "action": self.action,
            "role": self.role,
            "reason": self.reason,
        }


@dataclass(frozen=True)
class GroupStatus:
    """Groupe ambigu d'E3 et sa résolution ; seul un groupe non résolu a une composante."""

    group_id: str
    members: tuple[str, ...]
    resolution: GroupResolution
    decision_index: int | None
    component_id: str | None

    def to_dict(self) -> dict[str, Any]:
        return {
            "group_id": self.group_id,
            "members": list(self.members),
            "resolution": self.resolution,
            "decision_index": self.decision_index,
            "component_id": self.component_id,
        }


@dataclass(frozen=True)
class AmbiguousComponent:
    """Composante connexe de groupes ambigus non résolus. E5.6 n'en retiendra qu'un représentant,
    sauf pour des lieux qu'une décision keep_separate déclare distincts (`separated`)."""

    component_id: str
    members: tuple[str, ...]
    group_ids: tuple[str, ...]
    separated: tuple[tuple[str, ...], ...]  # membres d'une même décision keep_separate

    def to_dict(self) -> dict[str, Any]:
        return {
            "component_id": self.component_id,
            "members": list(self.members),
            "group_ids": list(self.group_ids),
            "separated": [list(pair) for pair in self.separated],
        }


@dataclass(frozen=True)
class PlaceAmbiguity:
    group_ids: tuple[str, ...]
    component_id: str | None
    resolution: PlaceResolution

    def to_dict(self) -> dict[str, Any]:
        return {
            "group_ids": list(self.group_ids),
            "component_id": self.component_id,
            "resolution": self.resolution,
        }


@dataclass(frozen=True)
class PlaceCuration:
    """Décisions et ambiguïté d'un lieu. Ne modifie ni ses scores ni sa pertinence touristique."""

    place_id: str
    decisions: tuple[PlaceDecision, ...]
    ambiguity: PlaceAmbiguity

    @property
    def excluded_by_decision(self) -> bool:
        return any(decision.excludes for decision in self.decisions)

    def to_dict(self) -> dict[str, Any]:
        return {
            "decisions": [decision.to_dict() for decision in self.decisions],
            "excluded_by_decision": self.excluded_by_decision,
            "ambiguity": self.ambiguity.to_dict(),
        }


@dataclass(frozen=True)
class DecisionResults:
    places: tuple[PlaceCuration, ...]  # un par lieu, dans l'ordre des place_id
    outcomes: tuple[DecisionOutcome, ...]  # un par décision, dans l'ordre du fichier
    groups: tuple[GroupStatus, ...]  # un par groupe ambigu, dans l'ordre des group_id
    components: tuple[AmbiguousComponent, ...]
    warnings: tuple[DecisionWarning, ...]

    def excluded_ids(self) -> frozenset[str]:
        return frozenset(p.place_id for p in self.places if p.excluded_by_decision)

    def get(self, place_id: str) -> PlaceCuration:
        return next(p for p in self.places if p.place_id == place_id)

    def decisions_report(self) -> dict[str, Any]:
        """Bloc « decisions » du rapport : {applied, unmatched}."""
        return {
            "applied": [o.to_dict() for o in self.outcomes if o.status == "applied"],
            "unmatched": [o.to_dict() for o in self.outcomes if o.status == "unmatched"],
        }


# ---------------------------------------------------------------------------
# Application
# ---------------------------------------------------------------------------


def _components(
    edges: Iterable[tuple[str, tuple[str, ...]]],
) -> list[tuple[tuple[str, ...], tuple[str, ...]]]:
    """Composantes connexes (membres triés, group_id triés) d'une liste de groupes."""
    parent: dict[str, str] = {}

    def find(node: str) -> str:
        parent.setdefault(node, node)
        while parent[node] != node:
            parent[node] = parent[parent[node]]
            node = parent[node]
        return node

    group_members: list[tuple[str, tuple[str, ...]]] = list(edges)
    for _, members in group_members:
        roots = [find(member) for member in members]
        for root in roots[1:]:
            parent[find(root)] = find(roots[0])
    by_root: dict[str, tuple[set[str], set[str]]] = {}
    for group_id, members in group_members:
        places, groups = by_root.setdefault(find(members[0]), (set(), set()))
        places.update(members)
        groups.add(group_id)
    return sorted((tuple(sorted(p)), tuple(sorted(g))) for p, g in by_root.values())


def apply_decisions(inputs: EnrichInputs, decisions: CatalogueDecisions) -> DecisionResults:
    """Applique les décisions humaines et construit les composantes ambiguës (voir le module).

    Fonction pure : ni les entrées, ni les scores, ni la pertinence ne sont modifiés.
    """
    known = set(inputs.place_ids())
    outcomes: list[DecisionOutcome] = []
    warnings: list[DecisionWarning] = []
    by_place: dict[str, list[PlaceDecision]] = {}
    applied: list[tuple[int, SamePlaceDecision | ExcludeDecision | KeepSeparateDecision]] = []

    for index, decision in enumerate(decisions.decisions):
        missing = tuple(p for p in decision.place_ids if p not in known)
        status: DecisionStatus = "unmatched" if missing else "applied"
        outcomes.append(
            DecisionOutcome(
                index, decision.action, decision.place_ids, decision.reason, status, missing
            )
        )
        if missing:
            warnings.append(
                DecisionWarning(
                    "decision_unmatched",
                    f"décision {index} ({decision.action}) non appliquée : lieu(x) absent(s) de la "
                    f"collecte {inputs.run_id} : {', '.join(missing)}",
                )
            )
            continue
        applied.append((index, decision))
        roles: list[tuple[str, DecisionRole]]
        if isinstance(decision, SamePlaceDecision):
            roles = [(decision.keep, "keep"), *((p, "drop") for p in decision.drop)]
        elif isinstance(decision, ExcludeDecision):
            roles = [(decision.place_id, "exclude")]
        else:
            roles = [(p, "keep_separate") for p in decision.members]
        for place_id, role in roles:
            by_place.setdefault(place_id, []).append(
                PlaceDecision(index, decision.action, role, decision.reason)
            )

    # Résolution des groupes ambigus par les décisions appliquées.
    same_place_sets = [
        (index, set(d.place_ids)) for index, d in applied if isinstance(d, SamePlaceDecision)
    ]
    separate_sets = [
        (index, set(d.members)) for index, d in applied if isinstance(d, KeepSeparateDecision)
    ]
    resolutions: dict[str, tuple[GroupResolution, int | None]] = {}
    for group in inputs.ambiguous_groups:
        members = set(group.members)
        resolution: tuple[GroupResolution, int | None] = ("unresolved", None)
        for index, places in same_place_sets:
            if members <= places:
                resolution = ("same_place", index)
                break
        else:
            for index, places in separate_sets:
                if members <= places:
                    resolution = ("keep_separate", index)
                    break
        resolutions[group.group_id] = resolution

    unresolved = [
        (g.group_id, g.members)
        for g in inputs.ambiguous_groups
        if resolutions[g.group_id][0] == "unresolved"
    ]
    components: list[AmbiguousComponent] = []
    component_of_group: dict[str, str] = {}
    component_of_place: dict[str, str] = {}
    for members, group_ids in _components(unresolved):
        component_id = "component:" + "+".join(members)
        separated = tuple(
            sorted(
                tuple(sorted(places & set(members)))
                for _, places in separate_sets
                if len(places & set(members)) >= 2
            )
        )
        components.append(AmbiguousComponent(component_id, members, group_ids, separated))
        component_of_group.update(dict.fromkeys(group_ids, component_id))
        component_of_place.update(dict.fromkeys(members, component_id))

    for index, places in separate_sets:
        groups = [g for g in inputs.ambiguous_groups if set(g.members) <= places]
        if not groups:
            warnings.append(
                DecisionWarning(
                    "keep_separate_without_group",
                    f"décision {index} (keep_separate) : aucun groupe ambigu ne relie "
                    f"{', '.join(sorted(places))} ; rien à séparer",
                )
            )

    groups_status = tuple(
        GroupStatus(
            g.group_id,
            g.members,
            resolutions[g.group_id][0],
            resolutions[g.group_id][1],
            component_of_group.get(g.group_id),
        )
        for g in inputs.ambiguous_groups
    )

    places: list[PlaceCuration] = []
    for place in inputs.places:
        component_id = component_of_place.get(place.place_id)
        place_resolution: PlaceResolution
        if not place.ambiguous_group_ids:
            place_resolution = "none"
        elif component_id is not None:
            place_resolution = "unresolved"
        else:
            place_resolution = "resolved_by_decision"
        places.append(
            PlaceCuration(
                place.place_id,
                tuple(by_place.get(place.place_id, ())),
                PlaceAmbiguity(place.ambiguous_group_ids, component_id, place_resolution),
            )
        )

    return DecisionResults(
        tuple(places), tuple(outcomes), groups_status, tuple(components), tuple(warnings)
    )


# ---------------------------------------------------------------------------
# Compteurs (avant sélection)
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class CurationCounts:
    """Compteurs distincts, qui peuvent se chevaucher : un lieu peut être à la fois non éligible,
    not_relevant et exclu par décision. Les candidats sont comptés lieu par lieu, jamais par
    soustraction des exclusions."""

    input: int
    eligible: int
    ineligible: int
    not_relevant: int
    excluded_by_decision: int
    candidates: int

    def to_dict(self) -> dict[str, int]:
        return {
            "input": self.input,
            "eligible": self.eligible,
            "ineligible": self.ineligible,
            "not_relevant": self.not_relevant,
            "excluded_by_decision": self.excluded_by_decision,
            "candidates": self.candidates,
        }


def _count(flags: Iterable[tuple[bool, bool, bool]]) -> CurationCounts:
    rows = list(flags)
    return CurationCounts(
        input=len(rows),
        eligible=sum(eligible for eligible, _, _ in rows),
        ineligible=sum(not eligible for eligible, _, _ in rows),
        not_relevant=sum(not_relevant for _, not_relevant, _ in rows),
        excluded_by_decision=sum(excluded for _, _, excluded in rows),
        candidates=sum(
            eligible and not not_relevant and not excluded
            for eligible, not_relevant, excluded in rows
        ),
    )


def curation_counts(
    inputs: EnrichInputs,
    scores: Iterable[PlaceScores],
    relevance: Iterable[TourismRelevance],
    results: DecisionResults,
) -> tuple[CurationCounts, Mapping[str, CurationCounts]]:
    """Compteurs globaux et par catégorie (triées). Candidat = éligible, pertinent (≠ not_relevant)
    et non exclu par décision ; la sélection (E5.6) applique ensuite ses propres règles."""
    eligible = {s.place_id: s.eligibility.eligible for s in scores}
    relevant = {r.place_id: r.value for r in relevance}
    excluded = results.excluded_ids()
    if set(eligible) != set(inputs.place_ids()) or set(relevant) != set(inputs.place_ids()):
        raise ValueError("scores et pertinence doivent couvrir exactement les lieux des entrées")
    flags = {
        p.place_id: (
            eligible[p.place_id],
            relevant[p.place_id] == "not_relevant",
            p.place_id in excluded,
        )
        for p in inputs.places
    }
    categories = sorted({p.category for p in inputs.places})
    by_category = {
        category: _count(flags[p.place_id] for p in inputs.places if p.category == category)
        for category in categories
    }
    return _count(flags.values()), by_category
