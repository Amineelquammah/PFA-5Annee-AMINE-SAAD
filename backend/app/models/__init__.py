"""Import de tous les modèles : nécessaire pour qu'Alembic voie l'ensemble des tables."""

from app.models.base import Base
from app.models.catalogue_load import CatalogueLoad
from app.models.category import Category
from app.models.itinerary import Itinerary, ItineraryStop
from app.models.poi import Poi

__all__ = ["Base", "CatalogueLoad", "Category", "Itinerary", "ItineraryStop", "Poi"]
