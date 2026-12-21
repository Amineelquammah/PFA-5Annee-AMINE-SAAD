"""Endpoint de calcul d'itinéraire optimisé."""

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.database import get_db
from app.routing.providers import HaversineProvider, OsrmProvider, RoutingProvider
from app.routing.service import UnknownPlacesError, plan_itinerary
from app.schemas.itinerary import ItineraryRequest, ItineraryResponse

router = APIRouter(tags=["itineraries"])


def routing_provider() -> RoutingProvider:
    """OSRM piéton par défaut ; ROUTING_PROVIDER=haversine pour travailler hors ligne."""
    settings = get_settings()
    if settings.routing_provider == "haversine":
        return HaversineProvider()
    return OsrmProvider(
        settings.osrm_base_url, settings.osrm_profile, timeout_s=settings.osrm_timeout_s
    )


@router.post("/itineraries", response_model=ItineraryResponse)
def create_itinerary(
    request: ItineraryRequest,
    db: Session = Depends(get_db),
    provider: RoutingProvider = Depends(routing_provider),
) -> ItineraryResponse:
    """Ordre de visite optimisé (plus proche voisin + 2-opt), trajets, durées et tracé."""
    try:
        return plan_itinerary(db, request, provider)
    except UnknownPlacesError as error:
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(error)) from error
