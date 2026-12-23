"""Lead service — CRUD, stage transitions, activity management."""

import uuid

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.exceptions import ForbiddenError, NotFoundError, ValidationError
from app.core.metrics import LEADS_CREATED_TOTAL, STAGE_TRANSITIONS_TOTAL
from app.models.activity import LeadActivity
from app.models.lead import (
    BUSINESS_DOMAINS,
    COLD_STAGES,
    IMMUTABLE_STAGES,
    LEAD_SOURCES,
    Lead,
    _next_cold_stage,
)
from app.schemas.lead import ActivityCreate, LeadCreate
from app.services.audit_service import AuditService


class LeadService:
    def __init__(self, db: AsyncSession):
        self.db = db
        self.audit = AuditService(db)

    # ── Create ────────────────────────────────────────────────────

    async def create_lead(self, data: LeadCreate, owner_id: uuid.UUID) -> Lead:
        if data.source.value not in LEAD_SOURCES:
            raise ValidationError(f"Invalid source: {data.source}")
        if data.business_domain and data.business_domain.value not in BUSINESS_DOMAINS:
            raise ValidationError(f"Invalid business_domain: {data.business_domain}")

        lead = Lead(
            source=data.source.value,
            business_domain=data.business_domain.value if data.business_domain else None,
            stage="new",
            activity_count=0,
            owner_id=owner_id,
            metadata_=data.metadata,
        )
        self.db.add(lead)
        await self.db.flush()

        LEADS_CREATED_TOTAL.labels(source=lead.source).inc()

        await self.audit.log("lead", lead.id, "created", actor_id=owner_id)
        return lead

    # ── Read ──────────────────────────────────────────────────────

    async def get_lead(self, lead_id: uuid.UUID) -> Lead:
        result = await self.db.execute(
            select(Lead)
            .options(
                selectinload(Lead.activities),
                selectinload(Lead.ai_evaluations),
                selectinload(Lead.sale),
            )
            .where(Lead.id == lead_id)
        )
        lead = result.scalar_one_or_none()
        if not lead:
            raise NotFoundError("Lead", str(lead_id))
        return lead

    async def list_leads(
        self,
        stage: str | None = None,
        source: str | None = None,
        owner_id: uuid.UUID | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> list[Lead]:
        q = select(Lead)
        if stage:
            q = q.where(Lead.stage == stage)
        if source:
            q = q.where(Lead.source == source)
        if owner_id:
            q = q.where(Lead.owner_id == owner_id)
        q = q.order_by(Lead.created_at.desc()).limit(limit).offset(offset)
        result = await self.db.execute(q)
        return list(result.scalars().all())

    async def count_by_stage(self) -> dict[str, int]:
        """Current number of leads in every cold stage, including empty ones."""
        result = await self.db.execute(select(Lead.stage, func.count(Lead.id)).group_by(Lead.stage))
        return dict.fromkeys(COLD_STAGES, 0) | dict(result.all())

    # ── Stage transition ──────────────────────────────────────────

    async def update_stage(
        self,
        lead_id: uuid.UUID,
        to_stage: str,
        actor_id: uuid.UUID | None = None,
        comment: str | None = None,
    ) -> Lead:
        lead = await self.get_lead(lead_id)

        # Validate: immutable stages cannot change
        if lead.stage in IMMUTABLE_STAGES:
            raise ForbiddenError(
                f"Stage '{lead.stage}' is immutable and cannot be changed",
                detail={"current_stage": lead.stage},
            )

        # Allow transition to 'lost' from any non-immutable stage
        if to_stage == "lost":
            previous = lead.stage
            lead.stage = "lost"
            await self.db.flush()
            STAGE_TRANSITIONS_TOTAL.labels(from_stage=previous, to_stage="lost").inc()
            await self.audit.log(
                "lead",
                lead.id,
                "stage_changed",
                actor_id=actor_id,
                payload={
                    "from": previous,
                    "to": "lost",
                    "comment": comment,
                },
            )
            return lead

        # Validate: only next stage in sequence is allowed
        expected_next = _next_cold_stage(lead.stage)
        if expected_next is None:
            raise ValidationError(
                f"No further stage transitions allowed from '{lead.stage}'",
                detail={"current_stage": lead.stage},
            )
        if to_stage != expected_next:
            raise ValidationError(
                f"Invalid stage transition: '{lead.stage}' → '{to_stage}'. "
                f"Expected next stage: '{expected_next}'",
                detail={
                    "current_stage": lead.stage,
                    "requested_stage": to_stage,
                    "expected_next": expected_next,
                },
            )

        # Transition to 'transferred' is handled by transfer_service (extra rules)
        if to_stage == "transferred":
            raise ValidationError(
                "Use the /transfer endpoint to move a lead to 'transferred' stage",
                detail={"hint": "POST /api/leads/{lead_id}/transfer"},
            )

        previous = lead.stage
        lead.stage = to_stage
        await self.db.flush()

        STAGE_TRANSITIONS_TOTAL.labels(from_stage=previous, to_stage=to_stage).inc()

        await self.audit.log(
            "lead",
            lead.id,
            "stage_changed",
            actor_id=actor_id,
            payload={"from": previous, "to": to_stage, "comment": comment},
        )
        return lead

    # ── Activities ────────────────────────────────────────────────

    async def add_activity(
        self,
        lead_id: uuid.UUID,
        data: ActivityCreate,
        actor_id: uuid.UUID | None = None,
    ) -> LeadActivity:
        lead = await self.get_lead(lead_id)

        activity = LeadActivity(
            lead_id=lead.id,
            type=data.type.value,
            direction=data.direction.value,
            text=data.text,
            actor_id=actor_id,
        )
        self.db.add(activity)
        lead.activity_count += 1
        await self.db.flush()

        await self.audit.log(
            "lead_activity",
            activity.id,
            "activity_added",
            actor_id=actor_id,
            payload={"lead_id": str(lead_id), "type": data.type.value},
        )
        return activity
