"""Recommandation : candidats depuis la base, pertinence sémantique ou repli, score hybride.

Modes, du plus riche au plus simple :
- `semantic` : centres d'intérêt encodés par le modèle, similarité cosinus avec `pois.embedding` ;
- `keyword` : repli si le modèle ou les embeddings manquent (part des mots retrouvés) ;
- `popularity` : sans centres d'intérêt, classement par notoriété, catégories et qualité.
"""

import numpy as np
from sqlalchemy.orm import Session

from app.models import Poi
from app.models.enums import KNOWN_HOURS_STATUSES
from app.recommendation.embeddings import load_matrix
from app.recommendation.encoder import Encoder
from app.recommendation.scoring import Candidate, Preferences, rank, visit_time
from app.recommendation.text import normalize_words, poi_text
from app.schemas.poi import PoiSummary
from app.schemas.recommendation import (
    RecommendationPlan,
    RecommendationRequest,
    RecommendationResponse,
    RecommendedPlace,
)
from app.services.poi_service import PoiFilters, base_query, summary_values
from app.services.pricing import CostStatus, pricing, unpriced_paid_warning


def _candidate(poi: Poi) -> Candidate:
    cost_status, cost = pricing(poi.estimated_cost_mad, poi.cost_origin, poi.tags)
    return Candidate(
        id=poi.id,
        category_code=poi.category.code,
        category_label=poi.category.name_fr,
        cost_mad=None if cost is None else float(cost),
        cost_status=cost_status,
        duration_min=poi.visit_duration_min,
        notoriety=None if poi.osm_notoriety_proxy is None else float(poi.osm_notoriety_proxy),
        quality=None if poi.rank_score is None else float(poi.rank_score),
        hours_known=poi.hours_status in KNOWN_HOURS_STATUSES,
    )


def _text(poi: Poi) -> str:
    return poi_text(
        name=poi.name,
        category_fr=poi.category.name_fr,
        category_en=poi.category.name_en,
        tags=poi.tags,
        description=poi.description_text,
        name_variants=((poi.enriched or {}).get("name") or {}).get("variants"),
    )


def recommend(
    db: Session, request: RecommendationRequest, encoder: Encoder | None
) -> RecommendationResponse:
    filters = PoiFilters(
        categories=request.categories if request.only_preferred_categories else [],
        known_hours_only=request.known_hours_only,
        latitude=request.latitude,
        longitude=request.longitude,
    )
    rows = db.execute(base_query(filters)).unique().all()
    summaries: dict[int, PoiSummary] = {}
    candidates: dict[int, Candidate] = {}
    texts: dict[int, str] = {}
    for poi, lat, lon, distance in rows:
        summaries[poi.id] = PoiSummary(**summary_values(poi, lat, lon, distance))
        candidates[poi.id] = _candidate(poi)
        texts[poi.id] = _text(poi)

    warnings: list[str] = []
    interests = (request.interests or "").strip()
    method = "popularity"
    model_name: str | None = None
    if interests:
        similarities = _semantic(db, interests, encoder, candidates.keys())
        if similarities is not None:
            method, model_name = "semantic", encoder.name  # type: ignore[union-attr]
        else:
            warnings.append(
                "Modèle d'IA ou embeddings indisponibles : pertinence calculée par mots-clés"
            )
            method = "keyword"
            similarities = _keyword(interests, texts)
        candidates = {
            pid: Candidate(**{**c.__dict__, "relevance": similarities.get(pid, 0.0)})
            for pid, c in candidates.items()
        }

    prefs = Preferences(
        has_interests=bool(interests),
        categories=frozenset(request.categories),
        budget_mad=request.budget_mad,
        available_minutes=request.available_minutes,
        pace=request.pace,
        prefer_popular=request.prefer_popular,
    )
    ranked = rank(list(candidates.values()), prefs, method)
    if not ranked:
        warnings.append("Aucun lieu ne respecte ces contraintes de budget et de temps")

    plan = [r for r in ranked if r.in_plan]
    unpriced = sum(r.candidate.cost_status is CostStatus.PAID_UNKNOWN for r in plan)
    if unpriced:
        warnings.append(unpriced_paid_warning(unpriced))
    items = [
        RecommendedPlace(
            place=summaries[r.candidate.id],
            score=r.score,
            semantic_similarity=(
                round(r.candidate.relevance, 4)
                if method == "semantic" and r.candidate.relevance is not None
                else None
            ),
            in_plan=r.in_plan,
            reasons=r.reasons,
        )
        for r in ranked[: request.limit]
    ]
    return RecommendationResponse(
        method=method,
        model=model_name,
        items=items,
        plan=RecommendationPlan(
            place_ids=[r.candidate.id for r in plan],
            total_cost_mad=sum(r.candidate.cost_mad or 0.0 for r in plan),
            total_visit_min=sum(r.candidate.duration_min or 60 for r in plan),
            budget_mad=request.budget_mad,
            visit_time_min=visit_time(prefs),
        ),
        warnings=warnings,
    )


def _semantic(db: Session, interests: str, encoder: Encoder | None, wanted) -> dict | None:
    if encoder is None:
        return None
    ids, matrix = load_matrix(db.connection())
    wanted = set(wanted)
    if not ids or not wanted <= set(ids):
        return None  # embeddings absents ou incomplets : le repli reste cohérent pour tous
    query = encoder.encode([interests])[0]
    norm = float(np.linalg.norm(query))
    if not np.isfinite(norm) or norm == 0:
        return None
    similarities = matrix @ (query / norm)
    return {pid: float(s) for pid, s in zip(ids, similarities, strict=True) if pid in wanted}


def _keyword(interests: str, texts: dict[int, str]) -> dict[int, float]:
    words = normalize_words(interests)
    if not words:
        return dict.fromkeys(texts, 0.0)
    return {pid: len(words & normalize_words(text)) / len(words) for pid, text in texts.items()}
