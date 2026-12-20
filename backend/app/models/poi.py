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
from app.models.enums import (
    CoordPrecision,
    CurationStatus,
    HoursStatus,
    OsmType,
    PoiSource,
    SelectionPhase,
    TourismRelevance,
    ValueOrigin,
)

if TYPE_CHECKING:
    from app.models.category import Category

# Dimension des vecteurs produits par paraphrase-multilingual-MiniLM-L12-v2.
EMBEDDING_DIM = 384

# Scores E5.4 arrondis à 6 décimales (ROUND_HALF_UP) : NUMERIC exact plutôt que REAL
# (ADR 007, D6).
SCORE_TYPE = Numeric(7, 6)


class Poi(TimestampMixin, Base):
    """Lieu touristique (Point Of Interest)."""

    __tablename__ = "pois"

    id: Mapped[int] = mapped_column(primary_key=True)
    # Identifiant métier stable produit par E3 (« osm:node/123 ») ; jamais le rang (ADR 007, D2).
    place_id: Mapped[str] = mapped_column(String(40))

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
    coord_precision: Mapped[CoordPrecision] = mapped_column(
        str_enum(CoordPrecision, "coord_precision")
    )
    # Éléments d'adresse présents uniquement ({street, housenumber, postcode, city}) ;
    # jamais une adresse complète fabriquée (ADR 007, D7).
    address: Mapped[dict[str, Any] | None] = mapped_column(JSONB)

    # --- Horaires ---
    opening_hours_raw: Mapped[str | None] = mapped_column(Text)
    opening_hours: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    hours_status: Mapped[HoursStatus] = mapped_column(
        str_enum(HoursStatus, "hours_status"),
        default=HoursStatus.UNKNOWN,
        server_default=HoursStatus.UNKNOWN,
    )
    # Horaires SUPPOSÉS de la catégorie ({raw, weekly, is_24_7}, origine « assumed ») ;
    # jamais copiés dans opening_hours (ADR 007, D8).
    assumed_opening_hours: Mapped[dict[str, Any] | None] = mapped_column(JSONB)

    # --- Attributs utilisés par la recommandation et l'optimisation ---
    estimated_cost_mad: Mapped[Decimal | None] = mapped_column(Numeric(8, 2))
    cost_origin: Mapped[ValueOrigin | None] = mapped_column(str_enum(ValueOrigin, "cost_origin"))
    visit_duration_min: Mapped[int | None]
    duration_origin: Mapped[ValueOrigin | None] = mapped_column(
        str_enum(ValueOrigin, "duration_origin")
    )
    # Réservé à une popularité réelle : non alimenté en E6 (ADR 007, D5).
    popularity_score: Mapped[float] = mapped_column(REAL, default=0.0, server_default="0")
    embedding: Mapped[list[float] | None] = mapped_column(ARRAY(REAL))

    # --- Scores et pertinence E5.4 ---
    data_quality: Mapped[Decimal] = mapped_column(SCORE_TYPE, default=0, server_default="0")
    rank_score: Mapped[Decimal | None] = mapped_column(SCORE_TYPE)
    # Indice de documentation dans OSM et Wikidata, pas une popularité (ADR 007, D5).
    osm_notoriety_proxy: Mapped[Decimal | None] = mapped_column(SCORE_TYPE)
    tourism_relevance: Mapped[TourismRelevance | None] = mapped_column(
        str_enum(TourismRelevance, "tourism_relevance")
    )

    # --- Sélection E5.6 : renseignée pour un lieu actif, NULL pour un lieu désactivé ---
    rank: Mapped[int | None]
    rank_in_category: Mapped[int | None]
    phase: Mapped[SelectionPhase | None] = mapped_column(
        str_enum(SelectionPhase, "selection_phase")
    )

    # Enregistrement complet du catalogue, bloc selection compris (ADR 007, D3).
    enriched: Mapped[dict[str, Any]] = mapped_column(JSONB)
    # Dernier chargement où le lieu figurait ; NULL pour un lieu manuel (ADR 007, D4).
    catalogue_load_id: Mapped[int | None] = mapped_column(
        ForeignKey("catalogue_loads.id", ondelete="RESTRICT")
    )

    # --- Curation ---
    curation_status: Mapped[CurationStatus] = mapped_column(
        str_enum(CurationStatus, "curation_status"),
        default=CurationStatus.AUTO,
        server_default=CurationStatus.AUTO,
    )
    is_active: Mapped[bool] = mapped_column(default=True, server_default=text("true"))

    category: Mapped[Category] = relationship(back_populates="pois")

    __table_args__ = (
        UniqueConstraint("osm_type", "osm_id", name="uq_pois_osm"),
        # Arbitre de l'UPSERT du chargeur : contrainte NON différée (ADR 007, D4).
        UniqueConstraint("place_id", name="uq_pois_place_id"),
        # Unicité du rang vérifiée au COMMIT : les rangs peuvent être réattribués ou échangés
        # pendant un chargement (ADR 007, D4). Les lieux inactifs ont rank NULL.
        UniqueConstraint("rank", name="uq_pois_rank", deferrable=True, initially="DEFERRED"),
        CheckConstraint(
            "source = 'manual' OR (osm_type IS NOT NULL AND osm_id IS NOT NULL)",
            name="osm_ref_required",
        ),
        # Pour un lieu OSM, place_id = osm:{osm_type}/{osm_id} (ADR 007, D2).
        CheckConstraint(
            "source <> 'osm' OR place_id = 'osm:' || osm_type || '/' || osm_id",
            name="place_id_osm",
        ),
        CheckConstraint("popularity_score BETWEEN 0 AND 1", name="popularity_range"),
        CheckConstraint("data_quality BETWEEN 0 AND 1", name="data_quality_range"),
        CheckConstraint("rank_score BETWEEN 0 AND 1", name="rank_score_range"),
        CheckConstraint("osm_notoriety_proxy BETWEEN 0 AND 1", name="osm_notoriety_proxy_range"),
        CheckConstraint(
            "(cost_origin IS NULL) = (estimated_cost_mad IS NULL)",
            name="cost_origin_consistency",
        ),
        CheckConstraint(
            "(duration_origin IS NULL) = (visit_duration_min IS NULL)",
            name="duration_origin_consistency",
        ),
        CheckConstraint("rank > 0", name="rank_positive"),
        CheckConstraint("rank_in_category > 0", name="rank_in_category_positive"),
        CheckConstraint(
            "(is_active AND rank IS NOT NULL AND rank_in_category IS NOT NULL "
            "AND phase IS NOT NULL) "
            "OR (NOT is_active AND rank IS NULL AND rank_in_category IS NULL AND phase IS NULL)",
            name="selection_state",
        ),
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
        Index("ix_pois_category_id_is_active", "category_id", "is_active"),
        Index(
            "ix_pois_name_trgm",
            "name",
            postgresql_using="gin",
            postgresql_ops={"name": "gin_trgm_ops"},
        ),
    )
