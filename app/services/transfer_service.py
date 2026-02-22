"""Transfer / Sale service — handles lead → sales pipeline with business rules."""

import uuid

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.exceptions import ConflictError, ForbiddenError, NotFoundError, ValidationError
from app.core.logging import get_logger
from app.core.metrics import TRANSFERS_REJECTED_TOTAL, TRANSFERS_TOTAL
from app.models.lead import Lead, SALES_STAGES, IMMUTABLE_STAGES, _next_sales_stage
from app.models.sale import Sale
from app.services.ai_service import AIService
from app.services.audit_service import AuditService
from app.services.lead_service import LeadService

logger = get_logger(__name__)
settings = get_settings()


class TransferService:
    def __init__(self, db: AsyncSession):
        self.db = db
        self.ai_service = AIService(db)
        self.lead_service = LeadService(db)
        self.audit = AuditService(db)

    async def transfer_to_sales(
        self,
        lead_id: uuid.UUID,
        actor_id: uuid.UUID | None = None,
        assigned_to: uuid.UUID | None = None,
    ) -> Sale:
        """
        Transfer a lead to sales pipeline.

        Business rules:
            1. Latest AI score >= TRANSFER_MIN_SCORE (0.6)
            2. business_domain IS NOT NULL
            3. Lead stage must be 'qualified' (next logical is 'transferred')
            4. No existing sale for this lead

        All operations run inside an explicit transaction block with row locking
        to guarantee atomicity.
        """
        # Use explicit nested transaction for atomicity guarantee
        async with self.db.begin_nested():
            # Lock the lead row to prevent race conditions
            result = await self.db.execute(
                select(Lead).where(Lead.id == lead_id).with_for_update()
            )
            lead = result.scalar_one_or_none()
            if not lead:
                raise NotFoundError("Lead", str(lead_id))

            # ── Rule: stage must be 'qualified' ──────────────────────
            if lead.stage != "qualified":
                raise ValidationError(
                    f"Lead must be in 'qualified' stage to transfer. Current: '{lead.stage}'",
                    detail={"current_stage": lead.stage, "required_stage": "qualified"},
                )

            # ── Rule: business_domain required ───────────────────────
            if not lead.business_domain:
                TRANSFERS_REJECTED_TOTAL.labels(reason="no_domain").inc()
                raise ForbiddenError(
                    "Cannot transfer: business_domain is not set",
                    detail={"lead_id": str(lead_id), "business_domain": None},
                )

            # ── Rule: AI score check ─────────────────────────────────
            latest_eval = await self.ai_service.get_latest_evaluation(lead_id)
            if not latest_eval:
                TRANSFERS_REJECTED_TOTAL.labels(reason="no_evaluation").inc()
                raise ForbiddenError(
                    "Cannot transfer: no AI evaluation found. Run AI analysis first.",
                    detail={"lead_id": str(lead_id), "ai_evaluation": None},
                )

            if float(latest_eval.score) < settings.TRANSFER_MIN_SCORE:
                TRANSFERS_REJECTED_TOTAL.labels(reason="low_score").inc()
                raise ForbiddenError(
                    f"Cannot transfer: AI score {latest_eval.score} is below "
                    f"minimum threshold {settings.TRANSFER_MIN_SCORE}",
                    detail={
                        "lead_id": str(lead_id),
                        "ai_score": float(latest_eval.score),
                        "min_score": settings.TRANSFER_MIN_SCORE,
                        "recommendation": latest_eval.recommendation,
                        "reason": latest_eval.reason,
                    },
                )

            # ── Rule: no duplicate sale ──────────────────────────────
            existing_sale = await self.db.execute(
                select(Sale).where(Sale.lead_id == lead_id)
            )
            if existing_sale.scalar_one_or_none():
                raise ConflictError(
                    "Sale already exists for this lead",
                    detail={"lead_id": str(lead_id)},
                )

            # ── All checks passed — perform transfer ────────────────
            sale = Sale(
                lead_id=lead.id,
                assigned_to=assigned_to,
                stage="new",
            )
            self.db.add(sale)

            lead.stage = "transferred"
            await self.db.flush()

            TRANSFERS_TOTAL.inc()

            await self.audit.log(
                "lead",
                lead.id,
                "transferred_to_sales",
                actor_id=actor_id,
                payload={
                    "sale_id": str(sale.id),
                    "ai_score": float(latest_eval.score),
                    "business_domain": lead.business_domain,
                    "assigned_to": str(assigned_to) if assigned_to else None,
                },
            )

            logger.info(
                "lead_transferred_to_sales",
                lead_id=str(lead_id),
                sale_id=str(sale.id),
                ai_score=float(latest_eval.score),
            )

        return sale

    async def get_sale(self, sale_id: uuid.UUID) -> Sale:
        result = await self.db.execute(select(Sale).where(Sale.id == sale_id))
        sale = result.scalar_one_or_none()
        if not sale:
            from app.core.exceptions import NotFoundError
            raise NotFoundError("Sale", str(sale_id))
        return sale

    async def list_sales(self, limit: int = 50, offset: int = 0) -> list[Sale]:
        result = await self.db.execute(
            select(Sale).order_by(Sale.created_at.desc()).limit(limit).offset(offset)
        )
        return list(result.scalars().all())

    # ── Sales pipeline stage transitions ────────────────────────

    async def update_sale_stage(
        self,
        sale_id: uuid.UUID,
        to_stage: str,
        actor_id: uuid.UUID | None = None,
        comment: str | None = None,
    ) -> Sale:
        """Update sale stage following the sales pipeline: new → kyc → agreement → paid.
        
        Uses explicit nested transaction for atomicity guarantee.
        """
        async with self.db.begin_nested():
            result = await self.db.execute(
                select(Sale).where(Sale.id == sale_id).with_for_update()
            )
            sale = result.scalar_one_or_none()
            if not sale:
                raise NotFoundError("Sale", str(sale_id))

            current = sale.stage

            # Immutable check
            if current in IMMUTABLE_STAGES:
                raise ForbiddenError(
                    f"Sale stage '{current}' is immutable and cannot be changed",
                    detail={"current_stage": current},
                )

            # Allow transition to 'lost' from any non-immutable stage
            if to_stage == "lost":
                sale.stage = "lost"
                await self.db.flush()
                await self.audit.log(
                    "sale", sale.id, "stage_changed",
                    actor_id=actor_id,
                    payload={"from": current, "to": "lost", "comment": comment},
                )
                logger.info(
                    "sale_stage_changed",
                    sale_id=str(sale_id),
                    from_stage=current,
                    to_stage="lost",
                )
                return sale

            # Validate next stage in sequence
            expected_next = _next_sales_stage(current)
            if expected_next is None:
                raise ValidationError(
                    f"No further stage transitions allowed from '{current}'",
                    detail={"current_stage": current},
                )
            if to_stage != expected_next:
                raise ValidationError(
                    f"Invalid sale stage transition: '{current}' → '{to_stage}'. "
                    f"Expected: '{expected_next}'",
                    detail={
                        "current_stage": current,
                        "requested_stage": to_stage,
                        "expected_next": expected_next,
                    },
                )

            sale.stage = to_stage
            await self.db.flush()

            await self.audit.log(
                "sale", sale.id, "stage_changed",
                actor_id=actor_id,
                payload={"from": current, "to": to_stage, "comment": comment},
            )
            
            logger.info(
                "sale_stage_changed",
                sale_id=str(sale_id),
                from_stage=current,
                to_stage=to_stage,
            )

        return sale
