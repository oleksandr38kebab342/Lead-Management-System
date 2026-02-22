"""Unit tests for transfer business rules."""

import uuid
from decimal import Decimal

import pytest
import pytest_asyncio
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import ConflictError, ForbiddenError, ValidationError
from app.models.ai_evaluation import AIEvaluation
from app.models.lead import Lead
from app.models.sale import Sale
from app.models.user import User
from app.services.transfer_service import TransferService


class TestTransferService:

    @pytest_asyncio.fixture
    async def transfer_service(self, db_session: AsyncSession):
        return TransferService(db_session)

    @pytest_asyncio.fixture
    async def qualified_lead(self, db_session: AsyncSession, test_user: User):
        lead = Lead(
            source="partner",
            business_domain="first",
            stage="qualified",
            activity_count=5,
            owner_id=test_user.id,
        )
        db_session.add(lead)
        await db_session.commit()
        return lead

    @pytest_asyncio.fixture
    async def good_evaluation(self, db_session: AsyncSession, qualified_lead: Lead):
        ev = AIEvaluation(
            lead_id=qualified_lead.id,
            score=Decimal("0.78"),
            recommendation="transfer_to_sales",
            reason="High activity, clear domain",
            model_version="v1.0.0",
            confidence=Decimal("0.85"),
        )
        db_session.add(ev)
        await db_session.commit()
        return ev

    @pytest.mark.asyncio
    async def test_successful_transfer(
        self,
        transfer_service: TransferService,
        qualified_lead: Lead,
        good_evaluation: AIEvaluation,
        test_user: User,
        db_session: AsyncSession,
    ):
        sale = await transfer_service.transfer_to_sales(
            qualified_lead.id, actor_id=test_user.id
        )
        assert sale is not None
        assert sale.lead_id == qualified_lead.id
        assert sale.stage == "new"
        # Lead should be transferred
        await db_session.refresh(qualified_lead)
        assert qualified_lead.stage == "transferred"

    @pytest.mark.asyncio
    async def test_transfer_without_domain_fails(
        self, db_session: AsyncSession, transfer_service: TransferService, test_user: User
    ):
        lead = Lead(
            source="manual",
            business_domain=None,
            stage="qualified",
            owner_id=test_user.id,
        )
        db_session.add(lead)
        await db_session.flush()

        ev = AIEvaluation(
            lead_id=lead.id,
            score=Decimal("0.80"),
            recommendation="transfer_to_sales",
            reason="test",
            model_version="v1.0.0",
        )
        db_session.add(ev)
        await db_session.commit()

        with pytest.raises(ForbiddenError, match="business_domain is not set"):
            await transfer_service.transfer_to_sales(lead.id, actor_id=test_user.id)

    @pytest.mark.asyncio
    async def test_transfer_with_low_score_fails(
        self, db_session: AsyncSession, transfer_service: TransferService, test_user: User
    ):
        lead = Lead(
            source="partner",
            business_domain="second",
            stage="qualified",
            owner_id=test_user.id,
        )
        db_session.add(lead)
        await db_session.flush()

        ev = AIEvaluation(
            lead_id=lead.id,
            score=Decimal("0.45"),
            recommendation="nurture",
            reason="Low engagement",
            model_version="v1.0.0",
        )
        db_session.add(ev)
        await db_session.commit()

        with pytest.raises(ForbiddenError, match="below minimum threshold"):
            await transfer_service.transfer_to_sales(lead.id, actor_id=test_user.id)

    @pytest.mark.asyncio
    async def test_transfer_without_evaluation_fails(
        self, db_session: AsyncSession, transfer_service: TransferService, test_user: User
    ):
        lead = Lead(
            source="partner",
            business_domain="first",
            stage="qualified",
            owner_id=test_user.id,
        )
        db_session.add(lead)
        await db_session.commit()

        with pytest.raises(ForbiddenError, match="no AI evaluation"):
            await transfer_service.transfer_to_sales(lead.id, actor_id=test_user.id)

    @pytest.mark.asyncio
    async def test_transfer_wrong_stage_fails(
        self, db_session: AsyncSession, transfer_service: TransferService, test_user: User
    ):
        lead = Lead(
            source="partner",
            business_domain="first",
            stage="contacted",  # not qualified
            owner_id=test_user.id,
        )
        db_session.add(lead)
        await db_session.commit()

        with pytest.raises(ValidationError, match="must be in 'qualified' stage"):
            await transfer_service.transfer_to_sales(lead.id, actor_id=test_user.id)

    @pytest.mark.asyncio
    async def test_duplicate_transfer_fails(
        self,
        db_session: AsyncSession,
        transfer_service: TransferService,
        qualified_lead: Lead,
        good_evaluation: AIEvaluation,
        test_user: User,
    ):
        # First transfer succeeds
        await transfer_service.transfer_to_sales(qualified_lead.id, actor_id=test_user.id)
        await db_session.commit()

        # Second transfer fails (lead is already transferred + sale exists)
        with pytest.raises((ConflictError, ValidationError, ForbiddenError)):
            await transfer_service.transfer_to_sales(qualified_lead.id, actor_id=test_user.id)
