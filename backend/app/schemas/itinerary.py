"""Contrats de l'API d'itinéraires (POST /api/v1/itineraries)."""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field, field_validator, model_validator

from app.schemas.poi import PoiSummary

MAX_STOPS = 12


class ItineraryRequest(BaseModel):
    poi_ids: list[int] = Field(min_length=1, max_length=MAX_STOPS)
    start_latitude: float | None = Field(default=None, ge=-90, le=90)
    start_longitude: float | None = Field(default=None, ge=-180, le=180)
    return_to_start: bool = False
    start_time: datetime | None = Field(
        default=None, description="Heure de départ (heures d'arrivée calculées si fournie)"
    )

    @field_validator("poi_ids")
    @classmethod
    def _unique(cls, value: list[int]) -> list[int]:
        if len(set(value)) != len(value):
            raise ValueError("lieux en double")
        return value

    @model_validator(mode="after")
    def _start_pair(self) -> "ItineraryRequest":
        if (self.start_latitude is None) != (self.start_longitude is None):
            raise ValueError("start_latitude et start_longitude vont ensemble")
        return self


class ItineraryStopOut(BaseModel):
    position: int
    place: PoiSummary
    leg_distance_m: float = Field(description="Distance depuis l'étape précédente (ou le départ)")
    leg_duration_s: float
    visit_duration_min: int
    arrival_offset_min: int = Field(description="Minutes écoulées depuis le départ à l'arrivée")
    arrival_time: datetime | None
    departure_time: datetime | None


class ItineraryResponse(BaseModel):
    routing_provider: Literal["osrm", "haversine"]
    start: tuple[float, float] = Field(description="(latitude, longitude) du départ")
    return_to_start: bool
    stops: list[ItineraryStopOut]
    return_leg_distance_m: float | None
    return_leg_duration_s: float | None
    total_distance_m: float
    total_travel_s: float
    total_visit_min: int
    total_duration_min: int
    total_cost_mad: float
    geometry: list[tuple[float, float]] = Field(description="Tracé [(latitude, longitude), …]")
    algorithm: dict[str, float | int | str]
    warnings: list[str]
