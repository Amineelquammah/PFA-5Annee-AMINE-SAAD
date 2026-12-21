"""Endpoint de recommandation personnalisée."""

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.recommendation.encoder import Encoder, get_encoder
from app.recommendation.service import recommend
from app.schemas.recommendation import RecommendationRequest, RecommendationResponse

router = APIRouter(tags=["recommendations"])


def encoder_dependency() -> Encoder | None:
    """Modèle chargé une seule fois depuis le cache local ; None si indisponible (repli)."""
    return get_encoder()


@router.post("/recommendations", response_model=RecommendationResponse)
def recommendations(
    request: RecommendationRequest,
    db: Session = Depends(get_db),
    encoder: Encoder | None = Depends(encoder_dependency),
) -> RecommendationResponse:
    """Lieux classés selon les préférences, avec score, explications et programme réalisable."""
    return recommend(db, request, encoder)
