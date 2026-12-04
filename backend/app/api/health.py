from fastapi import APIRouter, Depends, Response, status
from sqlalchemy.orm import Session

from app import __version__
from app.core.config import get_settings
from app.core.database import get_db
from app.schemas.health import HealthResponse
from app.services.health_service import check_database

router = APIRouter(tags=["health"])


@router.get(
    "/health",
    response_model=HealthResponse,
    responses={status.HTTP_503_SERVICE_UNAVAILABLE: {"model": HealthResponse}},
)
def health(response: Response, db: Session = Depends(get_db)) -> HealthResponse:
    """État de l'API et de ses dépendances. Renvoie 503 si l'une d'elles est en erreur."""
    checks = {"database": check_database(db)}
    healthy = all(check.status == "ok" for check in checks.values())
    if not healthy:
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
    return HealthResponse(
        status="ok" if healthy else "degraded",
        version=__version__,
        environment=get_settings().environment,
        checks=checks,
    )
