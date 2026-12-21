"""Configuration centralisée, lue depuis les variables d'environnement (ou un fichier .env)."""

from functools import lru_cache
from typing import Literal

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    app_name: str = "Marrakech Tourisme API"
    environment: Literal["dev", "test", "prod"] = "dev"
    log_level: str = "INFO"

    # Valeurs par défaut adaptées à une exécution sur l'hôte (port 5433 publié par Docker).
    # Dans le conteneur, docker-compose.yml les remplace pour pointer vers le service "db".
    database_url: str = "postgresql+psycopg://tourisme:tourisme@localhost:5433/tourisme"
    test_database_url: str = "postgresql+psycopg://tourisme:tourisme@localhost:5433/tourisme_test"

    # Liste JSON dans l'environnement, ex. CORS_ORIGINS='["http://localhost:3000"]'
    cors_origins: list[str] = ["*"]

    # Recommandations (ADR 001) : modèle Sentence Transformers et dossier de cache local.
    # L'API charge le modèle uniquement depuis ce cache (aucun téléchargement à la requête) ;
    # python -m app.recommendation.embed le télécharge une fois si nécessaire.
    embedding_model: str = "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2"
    model_cache_dir: str = "data/models/hf/hub"

    # Itinéraires (ADR 003) : OSRM piéton public par défaut ; "haversine" pour travailler hors
    # ligne. Le serveur router.project-osrm.org ignore le profil piéton (voiture uniquement).
    routing_provider: Literal["osrm", "haversine"] = "osrm"
    osrm_base_url: str = "https://routing.openstreetmap.de/routed-foot"
    osrm_profile: str = "foot"
    osrm_timeout_s: float = 8.0


@lru_cache
def get_settings() -> Settings:
    return Settings()
