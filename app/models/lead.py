"""Lead model with state machine stages."""

import uuid

from sqlalchemy import JSON, ForeignKey, Index, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base, GUID, TimestampMixin, UUIDPrimaryKeyMixin


# ── Cold-stage pipeline ──────────────────────────────────────────────
COLD_STAGES = ("new", "contacted", "qualified", "transferred", "lost")

# ── Sales pipeline ───────────────────────────────────────────────────
SALES_STAGES = ("new", "kyc", "agreement", "paid", "lost")

# Immutable stages — once set, cannot be changed back
IMMUTABLE_STAGES = {"transferred", "paid"}

# Valid lead sources
LEAD_SOURCES = ("scanner", "partner", "manual")

# Business domains
BUSINESS_DOMAINS = ("first", "second", "third")


def _next_cold_stage(current: str) -> str | None:
    """Return the next valid cold‑stage, or None if at the end / lost."""
    if current in IMMUTABLE_STAGES or current == "lost":
        return None
    try:
        idx = COLD_STAGES.index(current)
        return COLD_STAGES[idx + 1] if idx + 1 < len(COLD_STAGES) else None
    except ValueError:
        return None


def _next_sales_stage(current: str) -> str | None:
    if current in IMMUTABLE_STAGES or current == "lost":
        return None
    try:
        idx = SALES_STAGES.index(current)
        return SALES_STAGES[idx + 1] if idx + 1 < len(SALES_STAGES) else None
    except ValueError:
        return None


class Lead(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "leads"
    __table_args__ = (
        Index("ix_leads_stage", "stage"),
        Index("ix_leads_source", "source"),
        Index("ix_leads_owner", "owner_id"),
    )

    source: Mapped[str] = mapped_column(String(50), nullable=False)
    business_domain: Mapped[str | None] = mapped_column(String(50), nullable=True)
    stage: Mapped[str] = mapped_column(String(50), nullable=False, default="new")
    activity_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    owner_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("users.id"), nullable=False
    )
    metadata_: Mapped[dict | None] = mapped_column("metadata", JSON, nullable=True)

    # Relationships
    owner = relationship("User", back_populates="leads", lazy="selectin")
    activities = relationship(
        "LeadActivity", back_populates="lead", lazy="selectin", order_by="LeadActivity.created_at"
    )
    ai_evaluations = relationship(
        "AIEvaluation",
        back_populates="lead",
        lazy="selectin",
        order_by="AIEvaluation.created_at.desc()",
    )
    sale = relationship("Sale", back_populates="lead", uselist=False, lazy="selectin")
