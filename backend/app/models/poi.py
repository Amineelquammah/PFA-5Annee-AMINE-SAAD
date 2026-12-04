from __future__ import annotations

from decimal import Decimal
from typing import TYPE_CHECKING, Any

from geoalchemy2 import Geography
from geoalchemy2.elements import WKBElement
from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    ForeignKey,
    Index,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB, REAL
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base, TimestampMixin, str_enum
from app.models.enums import CurationStatus, HoursStatus, OsmType, PoiSource

if TYPE_CHECKING:
    from app.models.category import Category

# Dimension des vecteurs produits par paraphrase-multilingual-MiniLM-L12-v2.
EMBEDDING_DIM = 384


class Poi(TimestampMixin, Base):
    """Lieu touristique (Point Of Interest)."""

    __tablename__ = "pois"

    id: Mapped[int] = mapped_column(primary_key=True)

    # --- Provenance ---
    source: Mapped[PoiSource] = mapped_column(
        str_enum(PoiSource, "poi_source"), default=PoiSource.OSM, server_default=PoiSource.OSM
    )
    osm_type: Mapped[OsmType | None] = mapped_column(str_enum(OsmType, "osm_type"))
    osm_id: Mapped[int | None] = mapped_column(BigInteger)

    # --- Identité ---
    name: Mapped[str] = mapped_column(String(255))
    name_fr: Mapped[str | None] = mapped_column(String(255))
    name_ar: Mapped[str | None] = mapped_column(String(255))
    category_id: Mapped[int] = mapped_column(
        ForeignKey("categories.id", ondelete="RESTRICT"), index=True
    )
    description_text: Mapped[str | None] = mapped_column(Text)  # texte source de l'embedding
    tags: Mapped[dict[str, Any]] = mapped_column(
        JSONB, default=dict, server_default=text("'{}'::jsonb")
    )  # tags OSM bruts, conservés pour réexploitation

    # --- Localisation ---
    # geography : distances en mètres sans gérer de projection.
    geom: Mapped[WKBElement] = mapped_column(
        Geography(geometry_type="POINT", srid=4326, spatial_index=False)
    )
    address: Mapped[str | None] = mapped_column(String(500))

    # --- Horaires ---
    opening_hours_raw: Mapped[str | None] = mapped_column(Text)
    opening_hours: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    hours_status: Mapped[HoursStatus] = mapped_column(
        str_enum(HoursStatus, "hours_status"),
        default=HoursStatus.UNKNOWN,
        server_default=HoursStatus.UNKNOWN,
    )

    # --- Attributs utilisés par la recommandation et l'optimisation ---
    estimated_cost_mad: Mapped[Decimal | None] = mapped_column(Numeric(8, 2))
    visit_duration_min: Mapped[int | None]
    popularity_score: Mapped[float] = mapped_column(REAL, default=0.0, server_default="0")
    embedding: Mapped[list[float] | None] = mapped_column(ARRAY(REAL))

    # --- Qualité / curation ---
    data_quality: Mapped[float] = mapped_column(REAL, default=0.0, server_default="0")
    curation_status: Mapped[CurationStatus] = mapped_column(
        str_enum(CurationStatus, "curation_status"),
        default=CurationStatus.AUTO,
        server_default=CurationStatus.AUTO,
    )
    is_active: Mapped[bool] = mapped_column(default=True, server_default=text("true"))

    category: Mapped[Category] = relationship(back_populates="pois")

    __table_args__ = (
        UniqueConstraint("osm_type", "osm_id", name="uq_pois_osm"),
        CheckConstraint(
            "source = 'manual' OR (osm_type IS NOT NULL AND osm_id IS NOT NULL)",
            name="osm_ref_required",
        ),
        CheckConstraint("popularity_score BETWEEN 0 AND 1", name="popularity_range"),
        CheckConstraint("data_quality BETWEEN 0 AND 1", name="data_quality_range"),
        CheckConstraint(
            "estimated_cost_mad IS NULL OR estimated_cost_mad >= 0", name="cost_positive"
        ),
        CheckConstraint(
            "visit_duration_min IS NULL OR visit_duration_min > 0", name="duration_positive"
        ),
        CheckConstraint(
            f"embedding IS NULL OR array_length(embedding, 1) = {EMBEDDING_DIM}",
            name="embedding_dim",
        ),
        # Index spatial (requêtes de proximité / bbox) et index trigram (recherche approximative).
        Index("idx_pois_geom", "geom", postgresql_using="gist"),
        Index(
            "ix_pois_name_trgm",
            "name",
            postgresql_using="gin",
            postgresql_ops={"name": "gin_trgm_ops"},
        ),
    )
