"""Endpoints du catalogue : catégories et lieux (lecture seule)."""

from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.schemas.poi import CategoryOut, PoiDetail, PoiPage
from app.services import poi_service
from app.services.poi_service import PoiFilters

router = APIRouter(tags=["catalogue"])


@router.get("/categories", response_model=list[CategoryOut])
def list_categories(db: Session = Depends(get_db)) -> list[CategoryOut]:
    """Catégories du catalogue, avec le nombre de lieux actifs de chacune."""
    return poi_service.list_categories(db)


@router.get("/pois", response_model=PoiPage)
def list_pois(
    db: Session = Depends(get_db),
    category: Annotated[list[str] | None, Query(description="Code(s) de catégorie")] = None,
    q: Annotated[str | None, Query(max_length=100, description="Recherche dans les noms")] = None,
    max_cost: Annotated[float | None, Query(ge=0, description="Coût maximal (MAD)")] = None,
    max_duration: Annotated[int | None, Query(gt=0, description="Durée maximale (min)")] = None,
    known_hours_only: bool = False,
    lat: Annotated[float | None, Query(ge=-90, le=90)] = None,
    lon: Annotated[float | None, Query(ge=-180, le=180)] = None,
    radius_m: Annotated[float | None, Query(gt=0, le=50_000)] = None,
    sort: Literal["rank", "distance", "name"] = "rank",
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> PoiPage:
    """Lieux actifs, filtrés et paginés. `lat`/`lon` ajoutent la distance (mètres)."""
    if (lat is None) != (lon is None):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "lat et lon vont ensemble")
    if (radius_m is not None or sort == "distance") and lat is None:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT, "radius_m et sort=distance exigent lat et lon"
        )
    filters = PoiFilters(
        categories=category or [],
        query=q or None,
        max_cost_mad=max_cost,
        max_duration_min=max_duration,
        known_hours_only=known_hours_only,
        latitude=lat,
        longitude=lon,
        radius_m=radius_m,
    )
    return poi_service.list_pois(db, filters, limit=limit, offset=offset, sort=sort)


@router.get("/pois/{poi_id}", response_model=PoiDetail)
def get_poi(poi_id: int, db: Session = Depends(get_db)) -> PoiDetail:
    """Détail d'un lieu actif ; 404 s'il n'existe pas ou n'est plus actif."""
    poi = poi_service.get_poi(db, poi_id)
    if poi is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Lieu introuvable")
    return poi
