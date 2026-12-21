"""Routeur de la version 1 de l'API."""

from fastapi import APIRouter

from app.api.v1.catalogue import router as catalogue_router
from app.api.v1.itineraries import router as itineraries_router
from app.api.v1.recommendations import router as recommendations_router

api_v1_router = APIRouter()
api_v1_router.include_router(catalogue_router)
api_v1_router.include_router(recommendations_router)
api_v1_router.include_router(itineraries_router)
