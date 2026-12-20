from __future__ import annotations

from decimal import Decimal
from typing import TYPE_CHECKING, Any

from sqlalchemy import CheckConstraint, Numeric, String
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base, TimestampMixin

if TYPE_CHECKING:
    from app.models.poi import Poi


class Category(TimestampMixin, Base):
    __tablename__ = "categories"

    id: Mapped[int] = mapped_column(primary_key=True)
    code: Mapped[str] = mapped_column(String(50), unique=True)
    name_fr: Mapped[str] = mapped_column(String(100))
    name_en: Mapped[str] = mapped_column(String(100))
    icon: Mapped[str | None] = mapped_column(String(50))

    # Valeurs par défaut appliquées aux lieux dont la donnée est absente.
    default_duration_min: Mapped[int]
    default_cost_mad: Mapped[Decimal] = mapped_column(Numeric(8, 2), default=0, server_default="0")
    # Horaires SUPPOSÉS de la catégorie (origine « assumed », jamais confirmés), format E4 :
    # {"raw": "Mo-Su 09:00-18:00", "weekly": {"mo": [{"start", "end", "state"}], ...},
    #  "is_24_7": false} (ADR 007, D8).
    default_opening_hours: Mapped[dict[str, Any] | None] = mapped_column(JSONB)

    pois: Mapped[list[Poi]] = relationship(back_populates="category")

    __table_args__ = (
        CheckConstraint("default_duration_min > 0", name="duration_positive"),
        CheckConstraint("default_cost_mad >= 0", name="cost_positive"),
    )
