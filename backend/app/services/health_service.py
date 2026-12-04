"""Vérifications de santé des dépendances de l'API.

D'autres vérifications (ex. fournisseur d'itinéraires) s'ajouteront ici au fil des semaines.
"""

import logging

from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.schemas.health import ComponentHealth

logger = logging.getLogger(__name__)


def check_database(db: Session) -> ComponentHealth:
    """Vérifie que la base répond ET que PostGIS est disponible."""
    try:
        postgis_version = db.execute(text("SELECT PostGIS_Lib_Version()")).scalar_one()
    except SQLAlchemyError:
        logger.exception("Base de données injoignable")
        # Message volontairement générique : pas de fuite d'informations de connexion.
        return ComponentHealth(status="error", detail="database unreachable")
    return ComponentHealth(status="ok", detail=f"PostGIS {postgis_version}")
