"""E5.6 : sélection finale du catalogue (docs/adr/006, D4.5 et D5).

Étape pure et déterministe : aucun fichier n'est lu ni écrit (E5.7), aucune donnée n'est
modifiée, aucun lieu n'est fusionné. Ordre des opérations :

1. candidats = éligibles (E5.4), pertinents (tourism_relevance ≠ not_relevant, E5.4) et non exclus
   par une décision humaine (E5.5) ; le compte est vérifié avec curation_counts (E5.5) ;
2. composantes ambiguës non résolues (E5.5) : parmi leurs CANDIDATS, triés par rank_score
   décroissant puis place_id croissant, le premier est retenu comme représentant ; un membre
   suivant n'est retenu aussi que s'il est déclaré distinct (keep_separate) de tous les
   représentants déjà retenus ; les autres sont bloqués (ambiguous_blocked). Ce choix précède
   les quotas : un représentant arrêté par un quota n'est pas remplacé ;
3. à 5. trois phases (minimum, objectif, puis complément jusqu'au maximum de chaque catégorie,
   dans la limite de target_total) : à chaque pas, le meilleur
   candidat admissible toutes catégories confondues (rank_score décroissant, puis place_id). Un
   candidat est admissible si sa catégorie est sous la limite de la phase, sous son maximum et
   sous la part maximale (floor(max_share_per_category × target_total)), si le total est sous
   target_total et, pour le groupe food, si ce groupe est sous floor(max_share × target_total) ;
6. contrôle final : tant que food > max_share × total, le lieu food le moins bien classé est
   retiré (removed_by_food_cap), sans nouveau complément. Le plafond prime sur les minimums :
   une catégorie qui passe sous son minimum est signalée (impossible_quotas, alerte) ;
7. motifs : chaque lieu non retenu reçoit tous ses motifs applicables et un motif principal,
   le premier dans REASON_PRIORITY ;
8. résultat détaillé (SelectionResult).

target_total est le plafond effectif de la sélection, jamais forcé à la hausse : un total
inférieur donne target_reached = false et, sous min_total, l'alerte below_min_total. max_total
n'est qu'une borne de validation de la configuration ; il n'intervient pas ici. Les décisions
E5.5 ne sont jamais réinterprétées.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from decimal import Decimal
from typing import Any, Literal

from etl.enrich.decisions import AmbiguousComponent, DecisionResults, curation_counts
from etl.enrich.relevance import TourismRelevance
from etl.enrich.schema import EnrichInputs
from etl.enrich.scoring import PlaceScores, quantize, score_number
from etl.settings import CurationConfig

Phase = Literal["minimum", "target", "fill"]
RejectionReason = Literal[
    "decision_excluded",
    "not_eligible",
    "not_relevant",
    "ambiguous_blocked",
    "removed_by_food_cap",
    "category_full",
    "food_cap",
    "target_reached",
]
CategoryStatus = Literal["ok", "below_min", "below_target", "capped"]
QuotaReason = Literal["not_enough_candidates", "category_full", "food_cap", "target_reached"]

PHASES: tuple[Phase, ...] = ("minimum", "target", "fill")
# Priorité des motifs : la décision humaine d'abord (elle prime sur toute règle automatique),
# puis le prédicat de candidature (qualité, pertinence), l'ambiguïté (tranchée avant les quotas),
# le retrait par le contrôle final, enfin les limites de sélection, de la plus spécifique
# (catégorie) à la plus générale (objectif total).
REASON_PRIORITY: tuple[RejectionReason, ...] = (
    "decision_excluded",
    "not_eligible",
    "not_relevant",
    "ambiguous_blocked",
    "removed_by_food_cap",
    "category_full",
    "food_cap",
    "target_reached",
)
REVIEW_REASON = "secondary_relevance"
ALERT_BELOW_MIN_TOTAL = "below_min_total"
ALERT_FOOD_CAP_BELOW_MIN = "food_cap_below_min"


class SelectionError(Exception):
    """Entrées incohérentes (catégorie sans quota, compteurs divergents)."""


# ---------------------------------------------------------------------------
# 1. Candidats
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class PlaceStatus:
    """État d'un lieu avant sélection, tiré d'E5.4 et d'E5.5 sans recalcul."""

    place_id: str
    category: str
    name: str
    rank_score: Decimal
    eligible: bool
    relevance: str
    excluded_by_decision: bool

    @property
    def candidate(self) -> bool:
        return self.eligible and self.relevance != "not_relevant" and not self.excluded_by_decision

    @property
    def order(self) -> tuple[Decimal, str]:
        """Clé de tri explicite : rank_score décroissant, puis place_id croissant."""
        return (-self.rank_score, self.place_id)

    def predicate_reasons(self) -> tuple[RejectionReason, ...]:
        reasons: list[RejectionReason] = []
        if self.excluded_by_decision:
            reasons.append("decision_excluded")
        if not self.eligible:
            reasons.append("not_eligible")
        if self.relevance == "not_relevant":
            reasons.append("not_relevant")
        return tuple(reasons)


def place_statuses(
    inputs: EnrichInputs,
    scores: Iterable[PlaceScores],
    relevance: Iterable[TourismRelevance],
    decisions: DecisionResults,
) -> tuple[PlaceStatus, ...]:
    """État de chaque lieu, dans l'ordre des place_id ; tous les lieux doivent être couverts."""
    by_score = {s.place_id: s for s in scores}
    by_relevance = {r.place_id: r for r in relevance}
    ids = set(inputs.place_ids())
    if set(by_score) != ids or set(by_relevance) != ids:
        raise SelectionError("scores et pertinence doivent couvrir exactement les lieux")
    excluded = decisions.excluded_ids()
    return tuple(
        PlaceStatus(
            place_id=p.place_id,
            category=p.category,
            name=str(p.place["name"]["display"]),
            rank_score=by_score[p.place_id].rank_score,
            eligible=by_score[p.place_id].eligibility.eligible,
            relevance=by_relevance[p.place_id].value,
            excluded_by_decision=p.place_id in excluded,
        )
        for p in inputs.places
    )


# ---------------------------------------------------------------------------
# 2. Représentants des composantes ambiguës
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class BlockedMember:
    place_id: str
    kept: tuple[str, ...]  # représentants dont il n'est pas déclaré distinct

    def to_dict(self) -> dict[str, Any]:
        return {"place_id": self.place_id, "kept": list(self.kept)}


@dataclass(frozen=True)
class ComponentSelection:
    """Résolution d'une composante : candidats dans l'ordre de classement, représentants,
    membres bloqués. Une composante sans candidat n'a aucun représentant."""

    component_id: str
    members: tuple[str, ...]
    candidates: tuple[str, ...]
    representatives: tuple[str, ...]
    blocked: tuple[BlockedMember, ...]
    separated: tuple[tuple[str, ...], ...]

    def to_dict(self) -> dict[str, Any]:
        return {
            "component_id": self.component_id,
            "members": list(self.members),
            "candidates": list(self.candidates),
            "representatives": list(self.representatives),
            "blocked": [b.to_dict() for b in self.blocked],
            "separated": [list(group) for group in self.separated],
        }


def _distinct(a: str, b: str, separated: Iterable[tuple[str, ...]]) -> bool:
    return any(a in group and b in group for group in separated)


def choose_representatives(
    components: Iterable[AmbiguousComponent], statuses: Mapping[str, PlaceStatus]
) -> tuple[ComponentSelection, ...]:
    """Représentants de chaque composante (voir l'étape 2 en tête de module)."""
    selections = []
    for component in components:
        ranked = sorted(
            (statuses[m] for m in component.members if statuses[m].candidate),
            key=lambda s: s.order,
        )
        representatives: list[str] = []
        blocked: list[BlockedMember] = []
        for status in ranked:
            conflicts = tuple(
                r for r in representatives if not _distinct(status.place_id, r, component.separated)
            )
            if conflicts:
                blocked.append(BlockedMember(status.place_id, conflicts))
            else:
                representatives.append(status.place_id)
        selections.append(
            ComponentSelection(
                component.component_id,
                component.members,
                tuple(s.place_id for s in ranked),
                tuple(representatives),
                tuple(blocked),
                component.separated,
            )
        )
    return tuple(sorted(selections, key=lambda c: c.component_id))


# ---------------------------------------------------------------------------
# 3 à 6. Phases et plafonds
# ---------------------------------------------------------------------------


@dataclass
class _State:
    """État mutable, interne au calcul ; jamais exposé."""

    counts: Counter[str]
    food: int
    selected: dict[str, Phase]


def _admissible(
    status: PlaceStatus, limit: int, state: _State, curation: CurationConfig, food: frozenset[str]
) -> bool:
    count = state.counts[status.category]
    quota = curation.diversity.per_category[status.category]
    return (
        count < limit
        and count < quota.max
        and count < curation.category_share_cap
        and len(state.selected) < curation.catalogue.target_total
        and (status.category not in food or state.food < curation.food_cap)
    )


def run_phases(
    pool: Sequence[PlaceStatus], curation: CurationConfig
) -> tuple[dict[str, Phase], tuple[str, ...]]:
    """Phases minimum, objectif et complément, puis contrôle final du plafond food.

    `pool` : candidats non bloqués. Renvoie (phase de chaque lieu retenu, lieux retirés par le
    contrôle final, du premier au dernier retiré).
    """
    food = frozenset(curation.diversity.group_caps.food.categories)
    quotas = curation.diversity.per_category
    ordered = sorted(pool, key=lambda s: s.order)
    state = _State(Counter(), 0, {})
    for phase in PHASES:
        while True:
            chosen = None
            for status in ordered:
                if status.place_id in state.selected:
                    continue
                quota = quotas[status.category]
                limit = {"minimum": quota.min, "target": quota.target, "fill": quota.max}[phase]
                if _admissible(status, limit, state, curation, food):
                    chosen = status
                    break
            if chosen is None:
                break
            state.selected[chosen.place_id] = phase
            state.counts[chosen.category] += 1
            state.food += chosen.category in food

    share = curation.diversity.group_caps.food.max_share
    by_id = {s.place_id: s for s in ordered}
    removed: list[str] = []
    while state.food and Decimal(state.food) > share * len(state.selected):
        worst = max(
            (by_id[p] for p in state.selected if by_id[p].category in food), key=lambda s: s.order
        )
        del state.selected[worst.place_id]
        state.counts[worst.category] -= 1
        state.food -= 1
        removed.append(worst.place_id)
    return state.selected, tuple(removed)


# ---------------------------------------------------------------------------
# 7 et 8. Motifs et résultat
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class SelectedPlace:
    place_id: str
    category: str
    name: str
    rank_score: Decimal
    tourism_relevance: str
    rank: int
    rank_in_category: int
    phase: Phase

    def to_dict(self) -> dict[str, Any]:
        return {
            "place_id": self.place_id,
            "category": self.category,
            "rank_score": score_number(self.rank_score),
            "tourism_relevance": self.tourism_relevance,
            "selection": {
                "rank": self.rank,
                "rank_in_category": self.rank_in_category,
                "phase": self.phase,
            },
        }


@dataclass(frozen=True)
class RejectedPlace:
    """Lieu non retenu : motif principal (premier de REASON_PRIORITY) et tous ses motifs."""

    place_id: str
    category: str
    reason: RejectionReason
    reasons: tuple[RejectionReason, ...]
    component_id: str | None

    def to_dict(self) -> dict[str, Any]:
        return {
            "place_id": self.place_id,
            "category": self.category,
            "reason": self.reason,
            "reasons": list(self.reasons),
            "component_id": self.component_id,
        }


@dataclass(frozen=True)
class CategoryStats:
    category: str
    input: int
    eligible: int
    not_relevant: int
    excluded_by_decision: int
    candidates: int
    ambiguous_blocked: int
    available: int  # candidats non bloqués, en lice pour les phases
    selected: int
    removed_by_food_cap: int
    min: int
    target: int
    max: int
    status: CategoryStatus

    def to_dict(self) -> dict[str, Any]:
        return dict(self.__dict__)


@dataclass(frozen=True)
class QuotaShortfall:
    """Minimum impossible (impossible_quotas) ou objectif non atteint (unmet_targets)."""

    category: str
    expected: int
    selected: int
    candidates_available: int
    reason: QuotaReason

    def to_dict(self, label: str) -> dict[str, Any]:
        return {
            "category": self.category,
            label: self.expected,
            "selected": self.selected,
            "candidates_available": self.candidates_available,
            "reason": self.reason,
        }


@dataclass(frozen=True)
class ReviewItem:
    place_id: str
    category: str
    name: str
    reason: str = REVIEW_REASON

    def to_dict(self) -> dict[str, str]:
        return dict(self.__dict__)


@dataclass(frozen=True)
class SelectionResult:
    run_id: str
    parameters: Mapping[str, Any]
    selected: tuple[SelectedPlace, ...]  # par rang
    rejected: tuple[RejectedPlace, ...]  # par place_id
    components: tuple[ComponentSelection, ...]
    by_category: tuple[CategoryStats, ...]  # catégories de la configuration, triées
    totals: Mapping[str, Any]
    food: Mapping[str, Any]
    impossible_quotas: tuple[QuotaShortfall, ...]
    unmet_targets: tuple[QuotaShortfall, ...]
    alerts: tuple[str, ...]
    review_list: tuple[ReviewItem, ...]
    decisions: Mapping[str, Any]

    def selected_ids(self) -> tuple[str, ...]:
        return tuple(p.place_id for p in self.selected)

    def rejected_by(self, reason: RejectionReason) -> tuple[RejectedPlace, ...]:
        """Lieux dont `reason` figure parmi les motifs (les motifs peuvent se chevaucher)."""
        return tuple(r for r in self.rejected if reason in r.reasons)

    def report_dict(self) -> dict[str, Any]:
        """Contenu de selection_report.json, hors en-tête d'entrées (E5.7)."""
        blocked = [
            {"place_id": b.place_id, "component_id": c.component_id, "kept": list(b.kept)}
            for c in self.components
            for b in c.blocked
        ]
        return {
            "run_id": self.run_id,
            "parameters": dict(self.parameters),
            "totals": dict(self.totals),
            "by_category": [c.to_dict() for c in self.by_category],
            "groups": {"food": dict(self.food)},
            "impossible_quotas": [q.to_dict("min") for q in self.impossible_quotas],
            "unmet_targets": [q.to_dict("target") for q in self.unmet_targets],
            "alerts": list(self.alerts),
            "components": [c.to_dict() for c in self.components],
            "exclusions": {
                "ineligible": [r.to_dict() for r in self.rejected_by("not_eligible")],
                "by_decision": [r.to_dict() for r in self.rejected_by("decision_excluded")],
                "not_relevant": [r.to_dict() for r in self.rejected_by("not_relevant")],
                "ambiguous_blocked": blocked,
                "removed_by_food_cap": [
                    r.to_dict() for r in self.rejected_by("removed_by_food_cap")
                ],
            },
            "rejected": [r.to_dict() for r in self.rejected],
            "review_list": [item.to_dict() for item in self.review_list],
            "decisions": dict(self.decisions),
        }


def _quota_reasons(
    status: PlaceStatus,
    counts: Counter[str],
    food_count: int,
    total: int,
    curation: CurationConfig,
    food: frozenset[str],
) -> list[RejectionReason]:
    """Limites qui empêchent d'ajouter ce candidat à la sélection finale."""
    reasons: list[RejectionReason] = []
    quota = curation.diversity.per_category[status.category]
    count = counts[status.category]
    if count >= quota.max or count >= curation.category_share_cap:
        reasons.append("category_full")
    share = curation.diversity.group_caps.food.max_share
    if status.category in food and (
        food_count >= curation.food_cap or Decimal(food_count + 1) > share * (total + 1)
    ):
        reasons.append("food_cap")
    if total >= curation.catalogue.target_total:
        reasons.append("target_reached")
    return reasons


def _parameters(curation: CurationConfig) -> dict[str, Any]:
    food = curation.diversity.group_caps.food
    return {
        "bounds": {
            "min_total": curation.catalogue.min_total,
            "target_total": curation.catalogue.target_total,
            "max_total": curation.catalogue.max_total,
        },
        "target_total": curation.catalogue.target_total,
        "quotas": {
            code: {"min": t.min, "target": t.target, "max": t.max}
            for code, t in sorted(curation.diversity.per_category.items())
        },
        "max_share_per_category": score_number(curation.diversity.max_share_per_category),
        "category_share_cap": curation.category_share_cap,
        "group_caps": {
            "food": {
                "categories": list(food.categories),
                "max_share": score_number(food.max_share),
                "cap": curation.food_cap,
            }
        },
        "min_quality": score_number(curation.min_quality),
        "ranking_weights": {
            "quality": score_number(curation.ranking.quality),
            "osm_notoriety_proxy": score_number(curation.ranking.osm_notoriety_proxy),
        },
        "order": "rank_score décroissant, puis place_id croissant",
        "phases": list(PHASES),
        "reason_priority": list(REASON_PRIORITY),
    }


def select_catalogue(
    inputs: EnrichInputs,
    scores: Sequence[PlaceScores],
    relevance: Sequence[TourismRelevance],
    decisions: DecisionResults,
    curation: CurationConfig,
) -> SelectionResult:
    """Sélection finale (voir l'ordre des opérations en tête de module). Fonction pure."""
    statuses = place_statuses(inputs, scores, relevance, decisions)
    by_id = {s.place_id: s for s in statuses}
    quotas = curation.diversity.per_category
    if unknown := sorted({s.category for s in statuses if s.candidate} - set(quotas)):
        raise SelectionError(f"candidats de catégorie sans quota dans curation.yaml : {unknown}")
    food = frozenset(curation.diversity.group_caps.food.categories)

    # 1. Candidats, vérifiés avec les compteurs d'E5.5.
    totals_counts, by_category_counts = curation_counts(inputs, scores, relevance, decisions)
    candidates = [s for s in statuses if s.candidate]
    if len(candidates) != totals_counts.candidates:
        raise SelectionError("le prédicat de candidature diverge de curation_counts (E5.5)")

    # 2. Représentants, avant les quotas.
    components = choose_representatives(decisions.components, by_id)
    blocked_in = {b.place_id: c.component_id for c in components for b in c.blocked}
    component_of = {m: c.component_id for c in components for m in c.members}
    pool = [s for s in candidates if s.place_id not in blocked_in]

    # 3 à 6. Phases et contrôle final.
    phases, removed = run_phases(pool, curation)
    removed_set = set(removed)

    # Rangs.
    chosen = sorted((by_id[p] for p in phases), key=lambda s: s.order)
    in_category: Counter[str] = Counter()
    selected = []
    for rank, status in enumerate(chosen, start=1):
        in_category[status.category] += 1
        selected.append(
            SelectedPlace(
                status.place_id,
                status.category,
                status.name,
                status.rank_score,
                status.relevance,
                rank,
                in_category[status.category],
                phases[status.place_id],
            )
        )
    counts = Counter(s.category for s in chosen)
    food_count = sum(counts[c] for c in food)
    total = len(chosen)

    # 7. Motifs des lieux non retenus.
    rejected = []
    for status in statuses:
        if status.place_id in phases:
            continue
        reasons = list(status.predicate_reasons())
        if status.candidate:
            if status.place_id in blocked_in:
                reasons.append("ambiguous_blocked")
            elif status.place_id in removed_set:
                reasons.append("removed_by_food_cap")
            else:
                reasons += _quota_reasons(status, counts, food_count, total, curation, food)
        if not reasons:
            raise SelectionError(f"{status.place_id} non retenu sans motif identifiable")
        ordered_reasons = tuple(r for r in REASON_PRIORITY if r in reasons)
        rejected.append(
            RejectedPlace(
                status.place_id,
                status.category,
                ordered_reasons[0],
                ordered_reasons,
                component_of.get(status.place_id),
            )
        )

    # 8. Statistiques, quotas et alertes.
    available = Counter(s.category for s in pool)
    blocked_count = Counter(by_id[p].category for p in blocked_in)
    removed_count = Counter(by_id[p].category for p in removed)
    target_reached = total >= curation.catalogue.target_total
    food_saturated = food_count >= curation.food_cap or bool(removed)
    by_category = []
    impossible: list[QuotaShortfall] = []
    unmet: list[QuotaShortfall] = []
    for code in sorted(quotas):
        quota = quotas[code]
        n = counts[code]
        counted = by_category_counts.get(code)
        status_value: CategoryStatus
        if n < quota.min:
            status_value = "below_min"
        elif n < quota.target:
            status_value = "below_target"
        elif n >= min(quota.max, curation.category_share_cap):
            status_value = "capped"
        else:
            status_value = "ok"
        by_category.append(
            CategoryStats(
                category=code,
                input=counted.input if counted else 0,
                eligible=counted.eligible if counted else 0,
                not_relevant=counted.not_relevant if counted else 0,
                excluded_by_decision=counted.excluded_by_decision if counted else 0,
                candidates=counted.candidates if counted else 0,
                ambiguous_blocked=blocked_count[code],
                available=available[code],
                selected=n,
                removed_by_food_cap=removed_count[code],
                min=quota.min,
                target=quota.target,
                max=quota.max,
                status=status_value,
            )
        )
        for expected, bucket in ((quota.min, impossible), (quota.target, unmet)):
            if n >= expected or (bucket is unmet and n < quota.min):
                continue
            reason: QuotaReason
            if code in food and (removed_count[code] or (food_saturated and available[code] > n)):
                reason = "food_cap"
            elif available[code] < expected:
                reason = "not_enough_candidates"
            elif n >= min(quota.max, curation.category_share_cap):
                reason = "category_full"
            elif target_reached:
                reason = "target_reached"
            else:
                raise SelectionError(f"{code} : quota manqué sans cause identifiable")
            bucket.append(QuotaShortfall(code, expected, n, available[code], reason))

    alerts = []
    if total < curation.catalogue.min_total:
        alerts.append(ALERT_BELOW_MIN_TOTAL)
    if any(q.reason == "food_cap" for q in impossible):
        alerts.append(ALERT_FOOD_CAP_BELOW_MIN)

    totals = {
        **{
            key: getattr(totals_counts, key)
            for key in (
                "input",
                "eligible",
                "ineligible",
                "excluded_by_decision",
                "not_relevant",
                "candidates",
            )
        },
        "ambiguous_blocked": len(blocked_in),
        "removed_by_food_cap": len(removed),
        "selected": total,
        "target_reached": target_reached,
    }
    food_block = {
        "categories": sorted(food),
        "selected": food_count,
        "share": score_number(quantize(Decimal(food_count) / total)) if total else 0,
        "cap": curation.food_cap,
        "max_share": score_number(curation.diversity.group_caps.food.max_share),
    }
    review = tuple(
        ReviewItem(p.place_id, p.category, p.name)
        for p in selected
        if p.tourism_relevance == "secondary"
    )
    return SelectionResult(
        run_id=inputs.run_id,
        parameters=_parameters(curation),
        selected=tuple(selected),
        rejected=tuple(rejected),
        components=components,
        by_category=tuple(by_category),
        totals=totals,
        food=food_block,
        impossible_quotas=tuple(impossible),
        unmet_targets=tuple(unmet),
        alerts=tuple(alerts),
        review_list=review,
        decisions=decisions.decisions_report(),
    )
