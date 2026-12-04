from __future__ import annotations

import uuid
from datetime import datetime
from decimal import Decimal
from typing import TYPE_CHECKING, Any

from geoalchemy2 import Geography
from geoalchemy2.elements import WKBElement
from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Numeric, String, Text, func, text
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base, str_enum
from app.models.enums import HoursStatus, TransportMode

if TYPE_CHECKING:
    from app.models.poi import Poi


class Itinerary(Base):
    """Itinéraire optimisé. user_id sera ajouté avec l'authentification (phase 2)."""

    __tablename__ = "itineraries"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
        server_default=text("gen_random_uuid()"),
    )

    # --- Requête ---
    transport_mode: Mapped[TransportMode] = mapped_column(
        str_enum(TransportMode, "transport_mode"),
        default=TransportMode.FOOT,
        server_default=TransportMode.FOOT,
    )
    start_geom: Mapped[WKBElement] = mapped_column(
        Geography(geometry_type="POINT", srid=4326, spatial_index=False)
    )
    start_time: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    time_budget_min: Mapped[int]
    budget_mad: Mapped[Decimal] = mapped_column(Numeric(8, 2))
    return_to_start: Mapped[bool] = mapped_column(default=False, server_default=text("false"))

    # --- Résultat ---
    routing_provider: Mapped[str] = mapped_column(String(50))  # osrm_public, osrm_local, haversine
    total_distance_m: Mapped[int]
    total_travel_s: Mapped[int]
    total_visit_min: Mapped[int]
    total_cost_mad: Mapped[Decimal] = mapped_column(Numeric(8, 2))
    route_geom: Mapped[WKBElement | None] = mapped_column(
        Geography(geometry_type="LINESTRING", srid=4326, spatial_index=False)
    )
    # Statistiques de l'optimiseur : coût NN, coût 2-opt, itérations, durée de calcul...
    algo_stats: Mapped[dict[str, Any]] = mapped_column(
        JSONB, default=dict, server_default=text("'{}'::jsonb")
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    stops: Mapped[list[ItineraryStop]] = relationship(
        back_populates="itinerary",
        order_by="ItineraryStop.position",
        cascade="all, delete-orphan",
    )

    __table_args__ = (
        CheckConstraint("time_budget_min > 0", name="time_budget_positive"),
        CheckConstraint("budget_mad >= 0", name="budget_positive"),
        CheckConstraint(
            "total_distance_m >= 0 AND total_travel_s >= 0 AND total_visit_min >= 0 "
            "AND total_cost_mad >= 0",
            name="totals_positive",
        ),
    )


class ItineraryStop(Base):
    __tablename__ = "itinerary_stops"

    itinerary_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("itineraries.id", ondelete="CASCADE"), primary_key=True
    )
    position: Mapped[int] = mapped_column(primary_key=True)
    poi_id: Mapped[int] = mapped_column(ForeignKey("pois.id", ondelete="RESTRICT"), index=True)

    arrival_time: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    departure_time: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    leg_distance_m: Mapped[int]  # trajet depuis l'étape précédente
    leg_duration_s: Mapped[int]
    hours_status: Mapped[HoursStatus] = mapped_column(str_enum(HoursStatus, "hours_status"))
    warning: Mapped[str | None] = mapped_column(Text)

    itinerary: Mapped[Itinerary] = relationship(back_populates="stops")
    poi: Mapped[Poi] = relationship()

    __table_args__ = (
        CheckConstraint("position >= 0", name="position_positive"),
        CheckConstraint("departure_time >= arrival_time", name="departure_after_arrival"),
        CheckConstraint("leg_distance_m >= 0 AND leg_duration_s >= 0", name="leg_positive"),
    )
