"""Contrats de l'API de recommandation (POST /api/v1/recommendations)."""

from typing import Literal

from pydantic import BaseModel, Field, model_validator

from app.schemas.poi import PoiSummary

Pace = Literal["relaxed", "balanced", "intense"]


class RecommendationRequest(BaseModel):
    """Préférences du visiteur, envoyées à chaque requête (aucun compte, ADR 002)."""

    interests: str | None = Field(
        default=None,
        max_length=300,
        description="Centres d'intérêt en texte libre, ex. « art marocain, jardins calmes »",
    )
    categories: list[str] = Field(default_factory=list, description="Catégories préférées")
    only_preferred_categories: bool = Field(
        default=False, description="Vrai : ne proposer que les catégories préférées"
    )
    budget_mad: float | None = Field(default=None, ge=0, description="Budget total (MAD)")
    available_minutes: int | None = Field(
        default=None, gt=0, le=24 * 60, description="Temps disponible (min)"
    )
    pace: Pace = "balanced"
    prefer_popular: bool = True
    known_hours_only: bool = False
    latitude: float | None = Field(default=None, ge=-90, le=90)
    longitude: float | None = Field(default=None, ge=-180, le=180)
    limit: int = Field(default=20, ge=1, le=100)

    @model_validator(mode="after")
    def _position_pair(self) -> "RecommendationRequest":
        if (self.latitude is None) != (self.longitude is None):
            raise ValueError("latitude et longitude vont ensemble")
        return self


class RecommendedPlace(BaseModel):
    place: PoiSummary
    score: float = Field(description="Score hybride de 0 à 1 (ordre d'affichage)")
    semantic_similarity: float | None = Field(
        description="Similarité cosinus avec les centres d'intérêt (mode sémantique)"
    )
    in_plan: bool = Field(description="Retenu dans le programme qui respecte budget et temps")
    reasons: list[str]


class RecommendationPlan(BaseModel):
    place_ids: list[int]
    total_cost_mad: float
    total_visit_min: int
    budget_mad: float | None
    visit_time_min: int | None = Field(
        description="Part du temps disponible consacrée aux visites (selon le rythme)"
    )


class RecommendationResponse(BaseModel):
    method: Literal["semantic", "keyword", "popularity"]
    model: str | None
    items: list[RecommendedPlace]
    plan: RecommendationPlan
    warnings: list[str]
