"""Unit tests for lead state machine and stage transitions."""

import uuid
from decimal import Decimal

import pytest
import pytest_asyncio
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import ForbiddenError, ValidationError
from app.models.lead import (
    COLD_STAGES,
    IMMUTABLE_STAGES,
    Lead,
    _next_cold_stage,
)
from app.models.user import User
from app.models.ai_evaluation import AIEvaluation
from app.schemas.lead import LeadCreate, LeadSource, BusinessDomain
from app.services.lead_service import LeadService


class TestLeadStateMachine:
    """Test the cold-stage state machine logic."""

    def test_next_cold_stage_sequence(self):
        assert _next_cold_stage("new") == "contacted"
        assert _next_cold_stage("contacted") == "qualified"
        assert _next_cold_stage("qualified") == "transferred"
        assert _next_cold_stage("transferred") is None
        assert _next_cold_stage("lost") is None

    def test_immutable_stages(self):
        assert "transferred" in IMMUTABLE_STAGES
        assert "paid" in IMMUTABLE_STAGES

    def test_cold_stages_order(self):
        assert COLD_STAGES == ("new", "contacted", "qualified", "transferred", "lost")


class TestLeadService:

    @pytest_asyncio.fixture
    async def lead_service(self, db_session: AsyncSession):
        return LeadService(db_session)

    @pytest_asyncio.fixture
    async def sample_lead(self, db_session: AsyncSession, test_user: User):
        lead = Lead(
            source="partner",
            business_domain="first",
            stage="new",
            owner_id=test_user.id,
        )
        db_session.add(lead)
        await db_session.commit()
        return lead

    @pytest.mark.asyncio
    async def test_create_lead(self, lead_service: LeadService, test_user: User):
        data = LeadCreate(source=LeadSource.partner, business_domain=BusinessDomain.first)
        lead = await lead_service.create_lead(data, owner_id=test_user.id)
        assert lead.source == "partner"
        assert lead.business_domain == "first"
        assert lead.stage == "new"

    @pytest.mark.asyncio
    async def test_valid_stage_transition(
        self, lead_service: LeadService, sample_lead: Lead, test_user: User
    ):
        lead = await lead_service.update_stage(sample_lead.id, "contacted", actor_id=test_user.id)
        assert lead.stage == "contacted"

    @pytest.mark.asyncio
    async def test_skip_stage_raises(
        self, lead_service: LeadService, sample_lead: Lead, test_user: User
    ):
        # Trying to jump from 'new' to 'qualified' — must fail
        with pytest.raises(ValidationError, match="Invalid stage transition"):
            await lead_service.update_stage(sample_lead.id, "qualified", actor_id=test_user.id)

    @pytest.mark.asyncio
    async def test_immutable_stage_raises(
        self, db_session: AsyncSession, lead_service: LeadService, test_user: User
    ):
        lead = Lead(
            source="manual",
            stage="transferred",
            owner_id=test_user.id,
        )
        db_session.add(lead)
        await db_session.commit()

        with pytest.raises(ForbiddenError, match="immutable"):
            await lead_service.update_stage(lead.id, "lost", actor_id=test_user.id)

    @pytest.mark.asyncio
    async def test_transition_to_lost(
        self, lead_service: LeadService, sample_lead: Lead, test_user: User
    ):
        lead = await lead_service.update_stage(sample_lead.id, "lost", actor_id=test_user.id)
        assert lead.stage == "lost"

    @pytest.mark.asyncio
    async def test_transfer_via_stage_endpoint_rejected(
        self, db_session: AsyncSession, lead_service: LeadService, test_user: User
    ):
        lead = Lead(
            source="partner",
            business_domain="first",
            stage="qualified",
            owner_id=test_user.id,
        )
        db_session.add(lead)
        await db_session.commit()

        with pytest.raises(ValidationError, match="Use the /transfer endpoint"):
            await lead_service.update_stage(lead.id, "transferred", actor_id=test_user.id)
