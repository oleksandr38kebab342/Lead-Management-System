"""AI Evaluation model."""

import uuid

from sqlalchemy import JSON, ForeignKey, Index, Numeric, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import GUID, Base, TimestampMixin, UUIDPrimaryKeyMixin


class AIEvaluation(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "ai_evaluations"
    __table_args__ = (Index("ix_ai_evaluations_lead_created", "lead_id", "created_at"),)

    lead_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("leads.id", ondelete="CASCADE"), nullable=False
    )
    score: Mapped[float] = mapped_column(Numeric(3, 2), nullable=False)
    recommendation: Mapped[str] = mapped_column(String(50), nullable=False)
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    model_version: Mapped[str] = mapped_column(String(50), nullable=False)
    confidence: Mapped[float | None] = mapped_column(Numeric(3, 2), nullable=True)
    raw_response: Mapped[dict | None] = mapped_column(JSON, nullable=True)

    # Relationships
    lead = relationship("Lead", back_populates="ai_evaluations")
