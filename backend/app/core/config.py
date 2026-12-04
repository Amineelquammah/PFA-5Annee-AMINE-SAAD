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


@lru_cache
def get_settings() -> Settings:
    return Settings()
