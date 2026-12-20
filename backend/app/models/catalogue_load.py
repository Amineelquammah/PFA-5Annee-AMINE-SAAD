from datetime import datetime

from sqlalchemy import CHAR, DateTime, String, func
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base


class CatalogueLoad(Base):
    """Chargement réussi d'un catalogue E5.7 dans la base (ADR 007, D4).

    Une ligne par chargement validé : elle est créée dans la même transaction que l'écriture des
    lieux, donc annulée avec elle. Pas d'unicité sur catalogue_sha256 : un catalogue antérieur
    peut être rechargé ; l'idempotence se juge sur le dernier chargement.
    """

    __tablename__ = "catalogue_loads"

    id: Mapped[int] = mapped_column(primary_key=True)
    run_id: Mapped[str] = mapped_column(String(16))

    # Empreintes SHA-256 (hexadécimal) de la publication chargée et de sa configuration.
    catalogue_sha256: Mapped[str] = mapped_column(CHAR(64))
    enriched_sha256: Mapped[str] = mapped_column(CHAR(64))
    curation_sha256: Mapped[str] = mapped_column(CHAR(64))
    categories_sha256: Mapped[str] = mapped_column(CHAR(64))
    decisions_sha256: Mapped[str | None] = mapped_column(CHAR(64))  # fichier de décisions absent

    # Compteurs : chaque lieu du catalogue est classé une seule fois (ADR 007, D4).
    places_count: Mapped[int]
    inserted: Mapped[int] = mapped_column(default=0, server_default="0")
    updated: Mapped[int] = mapped_column(default=0, server_default="0")
    reactivated: Mapped[int] = mapped_column(default=0, server_default="0")
    deactivated: Mapped[int] = mapped_column(default=0, server_default="0")

    loaded_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
