"""Dédoublonnage : trois issues possibles pour une paire de candidats proches.

- FUSION SÛRE : même catégorie ET distance <= max_distance_m (50 m) ET noms similaires
  (>= min_name_similarity, 0,85) ET aucun conflit d'identifiant. Un même identifiant wikidata
  peut REMPLACER le critère du nom (Bab Agnaou / باب أكناو), jamais la distance ni la catégorie.
- AMBIGUË : un critère manque ou un conflit existe (voir `assess_pair`). Rien n'est fusionné :
  les deux lieux sont conservés et listés pour revue humaine (review_decisions.yaml).
- DISTINCTS : tous les autres cas, y compris deux lieux à 0 m portant des noms différents.
  La proximité seule ne mène JAMAIS à une fusion.

Garde-fou anti-chaîne : si A ressemble à B et B à C mais pas A à C, le groupe entier devient
ambigu au lieu d'être fusionné.

Fusion traçable : le lieu principal est choisi de façon déterministe ; aucune valeur n'est
écrasée en silence (valeurs non retenues dans `alternatives`, tags divergents dans
`tag_conflicts`) et les tags d'origine de chaque source sont conservés intégralement.
"""

from __future__ import annotations

import re
from collections import defaultdict
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from enum import StrEnum
from types import MappingProxyType
from typing import Any

from etl.settings import DedupSettings
from etl.transform.decisions import ReviewDecisions
from etl.transform.geo import haversine_m, pairs_within
from etl.transform.names import CleanName, similarity
from etl.transform.provenance import AltValue, Attribute, FieldStatus, SourceRef
from etl.transform.validate import TRACKED_ATTRIBUTES, Candidate

TYPE_RANK = MappingProxyType({"relation": 0, "way": 1, "node": 2})


class Outcome(StrEnum):
    MERGE = "merge"
    AMBIGUOUS = "ambiguous"
    DISTINCT = "distinct"


@dataclass(frozen=True)
class PairAssessment:
    a: str
    b: str
    outcome: Outcome
    criteria: Mapping[str, Any]
    reasons: tuple[str, ...]
    decided_by: str = "auto"  # "auto" ou "manual"

    def to_dict(self) -> dict[str, Any]:
        return {
            "members": [self.a, self.b],
            "outcome": self.outcome.value,
            "decided_by": self.decided_by,
            "criteria": dict(self.criteria),
            "reasons": list(self.reasons),
        }


# ---------------------------------------------------------------------------
# Comparaison d'une paire
# ---------------------------------------------------------------------------


def _present(candidate: Candidate, attribute: str) -> str | None:
    attr = candidate.attributes.get(attribute)
    return attr.value if attr and attr.status is FieldStatus.PRESENT else None


def website_domain(value: str | None) -> str | None:
    if not value:
        return None
    first = value.split(";")[0].strip().lower()
    host = re.sub(r"^https?://", "", first).split("/")[0].split(":")[0]
    return host.removeprefix("www.") or None


def phone_key(value: str | None) -> str | None:
    """9 derniers chiffres du premier numéro (+212 6…, 06…, 00212 6… → même clé)."""
    if not value:
        return None
    digits = re.sub(r"\D", "", value.split(";")[0])
    return digits[-9:] if len(digits) >= 9 else None


def identifier_conflicts(a: Candidate, b: Candidate) -> list[str]:
    conflicts = []
    for label, key in (
        ("wikidata", lambda c: _present(c, "wikidata")),
        ("website", lambda c: website_domain(_present(c, "website"))),
        ("phone", lambda c: phone_key(_present(c, "phone"))),
    ):
        va, vb = key(a), key(b)
        if va and vb and va != vb:
            conflicts.append(label)
    return conflicts


def assess_pair(
    a: Candidate, b: Candidate, distance: float, settings: DedupSettings
) -> PairAssessment:
    if (TYPE_RANK[a.source.osm_type], a.source.osm_id) > (
        TYPE_RANK[b.source.osm_type],
        b.source.osm_id,
    ):
        a, b = b, a
    sim = similarity(a.name.match_keys, b.name.match_keys)
    core = similarity(a.name.core_keys, b.name.core_keys)
    same_category = a.category == b.category
    category_ok = same_category or not settings.require_same_category
    wd_a, wd_b = _present(a, "wikidata"), _present(b, "wikidata")
    same_wikidata = wd_a is not None and wd_a == wd_b
    conflicts = identifier_conflicts(a, b)
    near = distance <= settings.max_distance_m
    in_review = distance <= settings.review_max_distance_m
    names_ok = sim >= settings.min_name_similarity

    criteria = {
        "distance_m": round(distance, 1),
        "name_similarity": round(sim, 3),
        "core_name_similarity": round(core, 3),
        "same_category": same_category,
        "categories": [a.category, b.category],
        "names": [a.name.display, b.name.display],
        "wikidata": [wd_a, wd_b],
        "conflicts": conflicts,
    }

    if near and category_ok and (names_ok or same_wikidata) and not conflicts:
        reasons = (
            "même catégorie" if same_category else "catégories différentes autorisées",
            f"distance {distance:.1f} m <= {settings.max_distance_m:g} m",
            f"noms similaires ({sim:.2f} >= {settings.min_name_similarity:g})"
            if names_ok
            else f"même identifiant wikidata {wd_a} (remplace le critère du nom)",
        )
        return PairAssessment(a.ref, b.ref, Outcome.MERGE, criteria, reasons)

    reasons_list = []
    if near and category_ok and (names_ok or same_wikidata) and conflicts:
        reasons_list.append("critères de fusion réunis mais conflit : " + ", ".join(conflicts))
    if names_ok and near and not category_ok:
        reasons_list.append("noms similaires mais catégories différentes")
    if same_wikidata and not (near and category_ok):
        reasons_list.append("même wikidata mais distance > seuil ou catégories différentes")
    if names_ok and category_ok and not near and in_review:
        reasons_list.append(
            f"noms similaires mais distance {distance:.1f} m > {settings.max_distance_m:g} m"
        )
    if (
        near
        and category_ok
        and settings.review_name_similarity <= sim < settings.min_name_similarity
    ):
        reasons_list.append(f"noms proches mais sous le seuil ({sim:.2f})")
    if near and not names_ok and core >= settings.min_name_similarity:
        reasons_list.append("noms identiques une fois retirés les mots génériques")

    if reasons_list:
        return PairAssessment(a.ref, b.ref, Outcome.AMBIGUOUS, criteria, tuple(reasons_list))
    return PairAssessment(a.ref, b.ref, Outcome.DISTINCT, criteria, ("critères non réunis",))


# ---------------------------------------------------------------------------
# Lieu nettoyé et fusion
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class PlaceSource:
    source: SourceRef
    role: str  # "primary" ou "merged"
    tags: Mapping[str, str]  # tags d'origine, intégralement

    def to_dict(self) -> dict[str, Any]:
        return {**self.source.to_dict(), "role": self.role, "tags": dict(sorted(self.tags.items()))}


@dataclass(frozen=True)
class CleanPlace:
    place_id: str
    category: str
    other_categories: tuple[str, ...]
    name: CleanName
    name_alternatives: tuple[tuple[str, str], ...]  # (nom affiché, source) des autres sources
    lat: float
    lon: float
    coord_source: str
    coord_from: str
    tags: Mapping[str, str]
    tag_origins: Mapping[str, str]  # tags complétés depuis une source secondaire → cette source
    tag_conflicts: Mapping[str, tuple[tuple[str, str], ...]]  # tag → ((valeur, source), …)
    attributes: Mapping[str, Attribute]
    sources: tuple[PlaceSource, ...]
    warnings: tuple[str, ...] = field(default=())

    def to_dict(self) -> dict[str, Any]:
        return {
            "place_id": self.place_id,
            "category": self.category,
            "other_categories": list(self.other_categories),
            "name": self.name.to_dict(),
            "name_alternatives": [{"display": d, "source": s} for d, s in self.name_alternatives],
            "coordinates": {
                "lat": self.lat,
                "lon": self.lon,
                "coord_source": self.coord_source,
                "source": self.coord_from,
            },
            "attributes": {name: attr.to_dict() for name, attr in self.attributes.items()},
            "tags": dict(sorted(self.tags.items())),
            "tag_origins": dict(sorted(self.tag_origins.items())),
            "tag_conflicts": {
                k: [{"value": v, "source": s} for v, s in values]
                for k, values in sorted(self.tag_conflicts.items())
            },
            "sources": [s.to_dict() for s in self.sources],
            "warnings": list(self.warnings),
        }


def primary_rank(candidate: Candidate) -> tuple[int, int, int, int, int]:
    """Lieu principal : wikidata, puis le plus d'attributs présents, de tags, puis relation >
    voie > nœud, puis le plus petit identifiant. Ordre total : le choix est déterministe."""
    present = sum(1 for a in candidate.attributes.values() if a.status is FieldStatus.PRESENT)
    return (
        0 if _present(candidate, "wikidata") else 1,
        -present,
        -len(candidate.tags),
        TYPE_RANK[candidate.source.osm_type],
        candidate.source.osm_id,
    )


def _same_value(a: Attribute | AltValue, b: Attribute | AltValue) -> bool:
    return (a.value or a.raw or "").strip().casefold() == (
        b.value or b.raw or ""
    ).strip().casefold()


def _merge_attribute(attrs: Sequence[Attribute]) -> tuple[Attribute, bool]:
    """Retient une valeur (présente > invalide > manquante, dans l'ordre des sources) et garde
    toutes les autres valeurs non manquantes en alternatives. Renvoie (attribut, conflit)."""
    chosen_index = next(
        (i for status in (FieldStatus.PRESENT, FieldStatus.INVALID)
         for i, a in enumerate(attrs) if a.status is status),
        0,
    )  # fmt: skip
    chosen = attrs[chosen_index]
    alternatives = list(chosen.alternatives)
    for index, attr in enumerate(attrs):
        if index != chosen_index and attr.status is not FieldStatus.MISSING:
            alternatives.append(attr.as_alternative())
        if index != chosen_index:
            alternatives.extend(attr.alternatives)
    conflict = chosen.status is FieldStatus.PRESENT and any(
        alt.status is FieldStatus.PRESENT and not _same_value(chosen, alt) for alt in alternatives
    )
    merged = Attribute(
        chosen.tag, chosen.value, chosen.raw, chosen.status, chosen.provenance, tuple(alternatives)
    )
    return merged, conflict


def build_place(members: Sequence[Candidate], priority: Mapping[str, int]) -> CleanPlace:
    ordered = sorted(members, key=primary_rank)
    primary, others = ordered[0], ordered[1:]

    attributes: dict[str, Attribute] = {}
    conflicts: list[str] = []
    for spec in TRACKED_ATTRIBUTES:
        attr, conflict = _merge_attribute([c.attributes[spec.name] for c in ordered])
        attributes[spec.name] = attr
        if conflict:
            conflicts.append(spec.name)

    tags = dict(primary.tags)
    tag_origins: dict[str, str] = {}
    tag_values: dict[str, dict[tuple[str, str], None]] = defaultdict(dict)
    for candidate in ordered:
        for key, value in candidate.tags.items():
            tag_values[key][(value, candidate.source.source)] = None
            if key not in tags:
                tags[key] = value
                tag_origins[key] = candidate.source.source
    tag_conflicts = {
        key: tuple(pairs)
        for key, pairs in tag_values.items()
        if len({value for value, _ in pairs}) > 1
    }

    categories = {primary.category}
    other_categories = set(primary.other_categories)
    for candidate in others:
        other_categories.update((candidate.category, *candidate.other_categories))
    other_categories -= categories

    warnings = {w for c in ordered for w in c.warnings}
    warnings.update(f"conflict_{name}" for name in conflicts)
    if others:
        warnings.add("merged")

    return CleanPlace(
        place_id=f"osm:{primary.ref}",
        category=primary.category,
        other_categories=tuple(sorted(other_categories, key=lambda c: priority.get(c, 10**6))),
        name=primary.name,
        name_alternatives=tuple((c.name.display, c.name.source) for c in others),
        lat=primary.lat,
        lon=primary.lon,
        coord_source=primary.coord_source,
        coord_from=primary.source.source,
        tags=MappingProxyType(tags),
        tag_origins=MappingProxyType(tag_origins),
        tag_conflicts=MappingProxyType(tag_conflicts),
        attributes=MappingProxyType(attributes),
        sources=tuple(
            PlaceSource(c.source, "primary" if c is primary else "merged", c.tags) for c in ordered
        ),
        warnings=tuple(sorted(warnings)),
    )


# ---------------------------------------------------------------------------
# Dédoublonnage complet
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class DuplicateGroup:
    outcome: Outcome  # MERGE ou AMBIGUOUS
    members: tuple[str, ...]
    primary: str | None
    pairs: tuple[PairAssessment, ...]
    decided_by: str  # "auto", "manual" ou "chain" (garde-fou anti-chaîne)
    reasons: tuple[str, ...]

    def to_dict(self) -> dict[str, Any]:
        return {
            "outcome": self.outcome.value,
            "members": list(self.members),
            "primary": self.primary,
            "decided_by": self.decided_by,
            "reasons": list(self.reasons),
            "pairs": [p.to_dict() for p in self.pairs],
        }


@dataclass(frozen=True)
class DecisionOutcome:
    members: tuple[str, ...]
    action: str
    reason: str
    applied: bool
    detail: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "members": list(self.members),
            "action": self.action,
            "reason": self.reason,
            "applied": self.applied,
            "detail": self.detail,
        }


@dataclass(frozen=True)
class DedupResult:
    places: tuple[CleanPlace, ...]
    merged: tuple[DuplicateGroup, ...]
    ambiguous: tuple[DuplicateGroup, ...]
    decisions: tuple[DecisionOutcome, ...]


class _UnionFind:
    def __init__(self, size: int) -> None:
        self.parent = list(range(size))

    def find(self, i: int) -> int:
        while self.parent[i] != i:
            self.parent[i] = self.parent[self.parent[i]]
            i = self.parent[i]
        return i

    def union(self, i: int, j: int) -> None:
        ri, rj = self.find(i), self.find(j)
        if ri != rj:
            self.parent[max(ri, rj)] = min(ri, rj)


def _candidate_pairs(
    cands: Sequence[Candidate], settings: DedupSettings
) -> dict[tuple[int, int], float]:
    pairs = {
        (i, j): d
        for i, j, d in pairs_within([(c.lat, c.lon) for c in cands], settings.review_max_distance_m)
    }
    by_wikidata: dict[str, list[int]] = defaultdict(list)
    for index, candidate in enumerate(cands):
        if wd := _present(candidate, "wikidata"):
            by_wikidata[wd].append(index)
    for indexes in by_wikidata.values():
        for x, i in enumerate(indexes):
            for j in indexes[x + 1 :]:
                pairs.setdefault(
                    (i, j), haversine_m(cands[i].lat, cands[i].lon, cands[j].lat, cands[j].lon)
                )
    return pairs


def deduplicate(
    candidates: Iterable[Candidate],
    settings: DedupSettings,
    priority: Mapping[str, int],
    decisions: ReviewDecisions | None = None,
) -> DedupResult:
    cands = sorted(candidates, key=lambda c: (TYPE_RANK[c.source.osm_type], c.source.osm_id))
    index = {c.ref: i for i, c in enumerate(cands)}

    def assess(i: int, j: int, distance: float | None = None) -> PairAssessment:
        if distance is None:
            distance = haversine_m(cands[i].lat, cands[i].lon, cands[j].lat, cands[j].lon)
        return assess_pair(cands[i], cands[j], distance, settings)

    assessments = {key: assess(*key, d) for key, d in _candidate_pairs(cands, settings).items()}

    # Décisions humaines : prioritaires sur la décision automatique, tracées.
    outcomes: list[DecisionOutcome] = []
    for decision in decisions.decisions if decisions else ():
        unknown = [m for m in decision.members if m not in index]
        if unknown:
            outcomes.append(
                DecisionOutcome(
                    decision.members, decision.action, decision.reason, False,
                    f"non appliquée : éléments absents de la collecte ou rejetés : {unknown}",
                )
            )  # fmt: skip
            continue
        members = sorted(index[m] for m in decision.members)
        outcome = Outcome.MERGE if decision.action == "merge" else Outcome.DISTINCT
        for x, i in enumerate(members):
            for j in members[x + 1 :]:
                base = assessments.get((i, j)) or assess(i, j)
                assessments[(i, j)] = PairAssessment(
                    base.a, base.b, outcome, base.criteria,
                    (f"décision manuelle ({decision.action}) : {decision.reason}",), "manual",
                )  # fmt: skip
        outcomes.append(
            DecisionOutcome(decision.members, decision.action, decision.reason, True, "appliquée")
        )

    union = _UnionFind(len(cands))
    for (i, j), assessment in sorted(assessments.items()):
        if assessment.outcome is Outcome.MERGE:
            union.union(i, j)
    components: dict[int, list[int]] = defaultdict(list)
    for i in range(len(cands)):
        components[union.find(i)].append(i)

    places: list[CleanPlace] = []
    merged_groups: list[DuplicateGroup] = []
    ambiguous_groups: list[DuplicateGroup] = []
    chain_pairs: set[tuple[int, int]] = set()

    for members in components.values():
        if len(members) == 1:
            places.append(build_place([cands[members[0]]], priority))
            continue
        pair_list = [
            assessments.get((i, j)) or assess(i, j)
            for x, i in enumerate(members)
            for j in members[x + 1 :]
        ]
        refs = tuple(cands[i].ref for i in members)
        failing = [p for p in pair_list if p.outcome is not Outcome.MERGE]
        if failing:
            # Garde-fou anti-chaîne : aucun membre n'est fusionné, le groupe part en revue.
            chain_pairs.update((i, j) for x, i in enumerate(members) for j in members[x + 1 :])
            places.extend(build_place([cands[i]], priority) for i in members)
            ambiguous_groups.append(
                DuplicateGroup(
                    Outcome.AMBIGUOUS, refs, None, tuple(pair_list), "chain",
                    tuple(f"{p.a} et {p.b} ne remplissent pas les critères de fusion"
                          for p in failing),
                )
            )  # fmt: skip
            continue
        place = build_place([cands[i] for i in members], priority)
        places.append(place)
        manual = any(p.decided_by == "manual" for p in pair_list)
        merged_groups.append(
            DuplicateGroup(
                Outcome.MERGE, refs, place.place_id.removeprefix("osm:"), tuple(pair_list),
                "manual" if manual else "auto",
                tuple(dict.fromkeys(r for p in pair_list for r in p.reasons)),
            )
        )  # fmt: skip

    for (i, j), assessment in sorted(assessments.items()):
        if assessment.outcome is Outcome.AMBIGUOUS and (i, j) not in chain_pairs:
            ambiguous_groups.append(
                DuplicateGroup(
                    Outcome.AMBIGUOUS, (assessment.a, assessment.b), None, (assessment,),
                    "auto", assessment.reasons,
                )
            )  # fmt: skip

    return DedupResult(
        places=tuple(sorted(places, key=lambda p: (priority.get(p.category, 10**6), p.place_id))),
        merged=tuple(sorted(merged_groups, key=lambda g: g.members)),
        ambiguous=tuple(sorted(ambiguous_groups, key=lambda g: g.members)),
        decisions=tuple(outcomes),
    )
