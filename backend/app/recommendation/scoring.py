"""Score hybride, contraintes et explications (fonctions pures, sans base ni modèle).

score = w_sem × pertinence + w_pop × notoriété + w_cat × catégorie préférée + w_q × qualité

- pertinence : similarité cosinus (mode sémantique) ou part des mots d'intérêt retrouvés (repli),
  ramenée à [0, 1] sur les candidats ;
- notoriété : osm_notoriety_proxy (indice de documentation OSM/Wikidata, pas une popularité
  mesurée) ;
- qualité : rank_score de la sélection E5 (qualité des données et notoriété).

Contraintes : un lieu dont le coût dépasse le budget, ou la durée le temps de visite, est écarté ;
le programme retient ensuite, dans l'ordre du score, les lieux qui tiennent dans le budget et le
temps restants. Un tarif inconnu compte pour 0, mais un lieu déclaré payant est écarté quand le
budget est nul.
"""

from collections.abc import Sequence
from dataclasses import dataclass

from app.services.pricing import CostStatus

# Part du temps disponible consacrée aux visites (le reste : trajets et pauses).
VISIT_TIME_SHARE = {"relaxed": 0.6, "balanced": 0.75, "intense": 0.9}
FALLBACK_DURATION_MIN = 60

WEIGHTS_WITH_INTERESTS = {"relevance": 0.55, "notoriety": 0.2, "category": 0.15, "quality": 0.1}
WEIGHTS_WITHOUT_INTERESTS = {"relevance": 0.0, "notoriety": 0.45, "category": 0.35, "quality": 0.2}


@dataclass(frozen=True)
class Candidate:
    id: int
    category_code: str
    category_label: str
    cost_mad: float | None
    cost_status: CostStatus
    duration_min: int | None
    notoriety: float | None
    quality: float | None
    hours_known: bool
    relevance: float | None = None  # similarité brute (cosinus ou part de mots)


@dataclass(frozen=True)
class Preferences:
    has_interests: bool
    categories: frozenset[str]
    budget_mad: float | None
    available_minutes: int | None
    pace: str
    prefer_popular: bool


@dataclass(frozen=True)
class Scored:
    candidate: Candidate
    score: float
    reasons: list[str]
    in_plan: bool = False


def visit_time(prefs: Preferences) -> int | None:
    if prefs.available_minutes is None:
        return None
    return round(prefs.available_minutes * VISIT_TIME_SHARE[prefs.pace])


def fits_alone(candidate: Candidate, prefs: Preferences) -> bool:
    if prefs.budget_mad is not None and (candidate.cost_mad or 0) > prefs.budget_mad:
        return False
    if prefs.budget_mad == 0 and candidate.cost_status is CostStatus.PAID_UNKNOWN:
        return False
    limit = visit_time(prefs)
    duration = candidate.duration_min or FALLBACK_DURATION_MIN
    return limit is None or duration <= limit


def _scaled(values: Sequence[float]) -> list[float]:
    low, high = min(values), max(values)
    if high - low < 1e-9:
        return [1.0 if high > 0 else 0.0 for _ in values]
    return [(v - low) / (high - low) for v in values]


def _weights(prefs: Preferences) -> dict[str, float]:
    weights = dict(WEIGHTS_WITH_INTERESTS if prefs.has_interests else WEIGHTS_WITHOUT_INTERESTS)
    if not prefs.prefer_popular:
        weights["notoriety"] /= 4
    if not prefs.categories:
        weights["category"] = 0.0
    total = sum(weights.values())
    return {key: value / total for key, value in weights.items()}


def _cost_reason(c: Candidate) -> str:
    match c.cost_status:
        case CostStatus.FREE:
            return "Accès gratuit"
        case CostStatus.PAID:
            return f"Tarif : {c.cost_mad:.0f} MAD"
        case CostStatus.ESTIMATED:
            return f"Tarif estimé : environ {c.cost_mad:.0f} MAD"
        case CostStatus.PAID_UNKNOWN:
            return "Payant : tarif non renseigné"
        case _:
            return "Tarif non renseigné"


def _reasons(c: Candidate, prefs: Preferences, relevance: float, method: str) -> list[str]:
    reasons: list[str] = []
    if prefs.has_interests and c.relevance is not None and relevance >= 0.5:
        if method == "semantic":
            reasons.append(
                f"Proche de vos centres d'intérêt (similarité {c.relevance:.2f})".replace(".", ",")
            )
        else:
            reasons.append("Mots de vos centres d'intérêt retrouvés dans sa description")
    if c.category_code in prefs.categories:
        reasons.append(f"Catégorie préférée : {c.category_label}")
    if (c.notoriety or 0) >= 0.5:
        reasons.append("Lieu très documenté (Wikipédia, Wikidata)")
    reasons.append(_cost_reason(c))
    if c.duration_min is not None:
        reasons.append(f"Environ {c.duration_min} min de visite")
    if c.hours_known:
        reasons.append("Horaires d'ouverture connus (OpenStreetMap)")
    return reasons


def rank(candidates: Sequence[Candidate], prefs: Preferences, method: str) -> list[Scored]:
    """Classe les candidats admissibles et marque ceux retenus dans le programme."""
    eligible = [c for c in candidates if fits_alone(c, prefs)]
    if not eligible:
        return []
    weights = _weights(prefs)
    relevance = _scaled([c.relevance or 0.0 for c in eligible])
    scored: list[Scored] = []
    for candidate, rel in zip(eligible, relevance, strict=True):
        parts = {
            "relevance": rel,
            "notoriety": candidate.notoriety or 0.0,
            "category": 1.0 if candidate.category_code in prefs.categories else 0.0,
            "quality": candidate.quality or 0.0,
        }
        score = sum(weights[key] * parts[key] for key in weights)
        scored.append(Scored(candidate, round(score, 4), _reasons(candidate, prefs, rel, method)))
    scored.sort(key=lambda s: (-s.score, s.candidate.id))
    return _plan(scored, prefs)


def _plan(scored: list[Scored], prefs: Preferences) -> list[Scored]:
    budget_left = prefs.budget_mad
    time_left = visit_time(prefs)
    result: list[Scored] = []
    for item in scored:
        cost = item.candidate.cost_mad or 0.0
        duration = item.candidate.duration_min or FALLBACK_DURATION_MIN
        fits = (budget_left is None or cost <= budget_left) and (
            time_left is None or duration <= time_left
        )
        if fits and time_left is None and budget_left is None:
            fits = len([r for r in result if r.in_plan]) < 8  # programme raisonnable sans limite
        if fits:
            if budget_left is not None:
                budget_left -= cost
            if time_left is not None:
                time_left -= duration
        result.append(Scored(item.candidate, item.score, item.reasons, in_plan=fits))
    return result
