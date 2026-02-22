"""Integration tests — full API end-to-end flows."""

import uuid
from decimal import Decimal

import pytest
import pytest_asyncio
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.ai_evaluation import AIEvaluation
from app.models.lead import Lead
from app.models.user import User


class TestHealthEndpoints:
    @pytest.mark.asyncio
    async def test_health(self, client: AsyncClient):
        resp = await client.get("/health")
        assert resp.status_code == 200
        data = resp.json()
        assert data["status"] == "ok"


class TestAuthFlow:
    @pytest.mark.asyncio
    async def test_register_and_login(self, client: AsyncClient):
        # Register
        resp = await client.post(
            "/auth/register",
            json={
                "name": "New User",
                "email": "newuser@test.com",
                "password": "secret123",
                "role": "manager",
            },
        )
        assert resp.status_code == 201
        assert resp.json()["email"] == "newuser@test.com"

        # Login
        resp = await client.post(
            "/auth/login",
            json={"email": "newuser@test.com", "password": "secret123"},
        )
        assert resp.status_code == 200
        assert "access_token" in resp.json()


class TestLeadCRUD:
    @pytest.mark.asyncio
    async def test_create_lead(self, client: AsyncClient):
        resp = await client.post(
            "/api/leads",
            json={"source": "partner", "business_domain": "first"},
        )
        assert resp.status_code == 201
        data = resp.json()
        assert data["source"] == "partner"
        assert data["stage"] == "new"

    @pytest.mark.asyncio
    async def test_get_lead(self, client: AsyncClient):
        # Create
        resp = await client.post("/api/leads", json={"source": "manual"})
        lead_id = resp.json()["id"]

        # Retrieve
        resp = await client.get(f"/api/leads/{lead_id}")
        assert resp.status_code == 200
        assert resp.json()["id"] == lead_id

    @pytest.mark.asyncio
    async def test_list_leads(self, client: AsyncClient):
        await client.post("/api/leads", json={"source": "scanner"})
        await client.post("/api/leads", json={"source": "partner"})
        resp = await client.get("/api/leads")
        assert resp.status_code == 200
        assert len(resp.json()) >= 2

    @pytest.mark.asyncio
    async def test_metadata_field_name(self, client: AsyncClient):
        """Verify metadata field is serialized as 'metadata' (not 'metadata_')."""
        resp = await client.post(
            "/api/leads",
            json={"source": "manual", "metadata": {"key": "value"}},
        )
        assert resp.status_code == 201
        data = resp.json()
        assert "metadata" in data
        assert "metadata_" not in data
        assert data["metadata"] == {"key": "value"}


class TestStageTransitions:
    @pytest.mark.asyncio
    async def test_valid_transition(self, client: AsyncClient):
        # Create lead
        resp = await client.post("/api/leads", json={"source": "partner"})
        lead_id = resp.json()["id"]

        # new -> contacted
        resp = await client.patch(
            f"/api/leads/{lead_id}/stage",
            json={"to_stage": "contacted"},
        )
        assert resp.status_code == 200
        assert resp.json()["new_stage"] == "contacted"

    @pytest.mark.asyncio
    async def test_skip_stage_returns_400(self, client: AsyncClient):
        resp = await client.post("/api/leads", json={"source": "partner"})
        lead_id = resp.json()["id"]

        # new -> qualified (skip contacted)
        resp = await client.patch(
            f"/api/leads/{lead_id}/stage",
            json={"to_stage": "qualified"},
        )
        assert resp.status_code == 400

    @pytest.mark.asyncio
    async def test_transition_to_lost(self, client: AsyncClient):
        resp = await client.post("/api/leads", json={"source": "manual"})
        lead_id = resp.json()["id"]

        resp = await client.patch(
            f"/api/leads/{lead_id}/stage",
            json={"to_stage": "lost"},
        )
        assert resp.status_code == 200
        assert resp.json()["new_stage"] == "lost"


class TestAIEvaluation:
    @pytest.mark.asyncio
    async def test_evaluate_lead(self, client: AsyncClient):
        resp = await client.post(
            "/api/leads",
            json={"source": "partner", "business_domain": "first"},
        )
        lead_id = resp.json()["id"]

        resp = await client.post(
            f"/api/leads/{lead_id}/ai_evaluate",
            json={"sync": True},
        )
        assert resp.status_code == 200
        data = resp.json()
        assert "score" in data
        assert "recommendation" in data
        assert "model_version" in data

    @pytest.mark.asyncio
    async def test_async_evaluate_lead(self, client: AsyncClient):
        """Test async AI evaluation mode returns pending status immediately."""
        resp = await client.post(
            "/api/leads",
            json={"source": "partner", "business_domain": "second"},
        )
        lead_id = resp.json()["id"]

        # Mock the background task to avoid real DB session issues in tests
        from unittest.mock import AsyncMock, patch

        with patch(
            "app.workers.ai_worker.run_ai_evaluation_background",
            new_callable=AsyncMock,
        ):
            resp = await client.post(
                f"/api/leads/{lead_id}/ai_evaluate",
                json={"sync": False},
            )
        assert resp.status_code == 200
        data = resp.json()
        assert data["recommendation"] == "pending"
        assert "model_version" in data

    @pytest.mark.asyncio
    async def test_evaluation_history(self, client: AsyncClient):
        resp = await client.post("/api/leads", json={"source": "scanner"})
        lead_id = resp.json()["id"]

        # Run two evaluations (force_refresh=True on second to bypass cache)
        await client.post(f"/api/leads/{lead_id}/ai_evaluate", json={"sync": True})
        await client.post(f"/api/leads/{lead_id}/ai_evaluate", json={"sync": True, "force_refresh": True})

        resp = await client.get(f"/api/leads/{lead_id}/ai_evaluations")
        assert resp.status_code == 200
        assert len(resp.json()) >= 2


class TestTransferFlow:
    @pytest.mark.asyncio
    async def test_successful_transfer(
        self, client: AsyncClient, db_session: AsyncSession, test_user: User
    ):
        """Full flow: create → contacted → qualified → evaluate → transfer."""
        # Create lead
        resp = await client.post(
            "/api/leads",
            json={"source": "partner", "business_domain": "first"},
        )
        lead_id = resp.json()["id"]

        # new → contacted
        resp = await client.patch(
            f"/api/leads/{lead_id}/stage",
            json={"to_stage": "contacted"},
        )
        assert resp.status_code == 200

        # contacted → qualified
        resp = await client.patch(
            f"/api/leads/{lead_id}/stage",
            json={"to_stage": "qualified"},
        )
        assert resp.status_code == 200

        # Insert a high-score evaluation directly
        ev = AIEvaluation(
            lead_id=uuid.UUID(lead_id),
            score=Decimal("0.85"),
            recommendation="transfer_to_sales",
            reason="High engagement",
            model_version="v1.0.0",
            confidence=Decimal("0.90"),
        )
        db_session.add(ev)
        await db_session.commit()

        # Transfer
        resp = await client.post(
            f"/api/leads/{lead_id}/transfer",
            json={},
        )
        assert resp.status_code == 201
        data = resp.json()
        assert data["lead_stage"] == "transferred"
        assert "sale_id" in data

        # Verify sale exists
        sale_id = data["sale_id"]
        resp = await client.get(f"/api/sales/{sale_id}")
        assert resp.status_code == 200

    @pytest.mark.asyncio
    async def test_transfer_no_domain_returns_403(self, client: AsyncClient):
        """Transfer without business_domain should fail."""
        resp = await client.post("/api/leads", json={"source": "manual"})
        lead_id = resp.json()["id"]

        # Advance to qualified
        await client.patch(f"/api/leads/{lead_id}/stage", json={"to_stage": "contacted"})
        await client.patch(f"/api/leads/{lead_id}/stage", json={"to_stage": "qualified"})

        resp = await client.post(f"/api/leads/{lead_id}/transfer", json={})
        assert resp.status_code == 403

    @pytest.mark.asyncio
    async def test_transfer_low_score_returns_403(
        self, client: AsyncClient, db_session: AsyncSession
    ):
        """Transfer with AI score < 0.6 should fail."""
        resp = await client.post(
            "/api/leads",
            json={"source": "partner", "business_domain": "second"},
        )
        lead_id = resp.json()["id"]

        await client.patch(f"/api/leads/{lead_id}/stage", json={"to_stage": "contacted"})
        await client.patch(f"/api/leads/{lead_id}/stage", json={"to_stage": "qualified"})

        # Inject low score
        ev = AIEvaluation(
            lead_id=uuid.UUID(lead_id),
            score=Decimal("0.35"),
            recommendation="nurture",
            reason="Low activity",
            model_version="v1.0.0",
        )
        db_session.add(ev)
        await db_session.commit()

        resp = await client.post(f"/api/leads/{lead_id}/transfer", json={})
        assert resp.status_code == 403


class TestRBAC:
    """Test role-based access control enforcement."""

    @pytest.mark.asyncio
    async def test_admin_endpoint_requires_admin(self, client: AsyncClient):
        """Manager role should be rejected from admin endpoints."""
        resp = await client.get("/api/admin/ai/status")
        assert resp.status_code == 403

    @pytest.mark.asyncio
    async def test_admin_can_access_admin_endpoint(self, admin_client: AsyncClient):
        """Admin role can access admin endpoints."""
        resp = await admin_client.get("/api/admin/ai/status")
        assert resp.status_code == 200
        data = resp.json()
        assert "model_version" in data

    @pytest.mark.asyncio
    async def test_admin_retrain_endpoint(self, admin_client: AsyncClient):
        """Admin can trigger retrain."""
        resp = await admin_client.post(
            "/api/admin/ai/retrain",
            json={"reason": "test retrain"},
        )
        assert resp.status_code == 200
        data = resp.json()
        assert "status" in data

    @pytest.mark.asyncio
    async def test_sales_cannot_create_lead(self, sales_client: AsyncClient):
        """Sales role should not be able to create leads."""
        resp = await sales_client.post(
            "/api/leads",
            json={"source": "manual"},
        )
        assert resp.status_code == 403

    @pytest.mark.asyncio
    async def test_sales_can_read_leads(self, sales_client: AsyncClient):
        """Sales role can read leads list."""
        resp = await sales_client.get("/api/leads")
        assert resp.status_code == 200

    @pytest.mark.asyncio
    async def test_unauthenticated_rejected(self, db_session: AsyncSession):
        """Requests without auth should be rejected."""
        from httpx import ASGITransport, AsyncClient as AC
        from app.core.database import get_db
        from app.main import app

        async def _override_db():
            yield db_session

        app.dependency_overrides[get_db] = _override_db

        transport = ASGITransport(app=app)
        async with AC(transport=transport, base_url="http://test") as ac:
            resp = await ac.get("/api/leads")
            assert resp.status_code in (401, 403)

        app.dependency_overrides.clear()


class TestSalesPipeline:
    """Test sales stage transitions."""

    @pytest.mark.asyncio
    async def test_sale_stage_transitions(
        self, client: AsyncClient, db_session: AsyncSession, test_user: User
    ):
        """Test sales pipeline: sale new → kyc → agreement → paid."""
        # Create and transfer a lead first
        resp = await client.post(
            "/api/leads",
            json={"source": "partner", "business_domain": "first"},
        )
        lead_id = resp.json()["id"]

        await client.patch(f"/api/leads/{lead_id}/stage", json={"to_stage": "contacted"})
        await client.patch(f"/api/leads/{lead_id}/stage", json={"to_stage": "qualified"})

        ev = AIEvaluation(
            lead_id=uuid.UUID(lead_id),
            score=Decimal("0.85"),
            recommendation="transfer_to_sales",
            reason="High engagement",
            model_version="v1.0.0",
        )
        db_session.add(ev)
        await db_session.commit()

        resp = await client.post(f"/api/leads/{lead_id}/transfer", json={})
        assert resp.status_code == 201
        sale_id = resp.json()["sale_id"]

        # Advance sale: new → kyc
        resp = await client.patch(
            f"/api/sales/{sale_id}/stage",
            json={"to_stage": "kyc"},
        )
        assert resp.status_code == 200
        assert resp.json()["stage"] == "kyc"

        # kyc → agreement
        resp = await client.patch(
            f"/api/sales/{sale_id}/stage",
            json={"to_stage": "agreement"},
        )
        assert resp.status_code == 200

        # agreement → paid
        resp = await client.patch(
            f"/api/sales/{sale_id}/stage",
            json={"to_stage": "paid"},
        )
        assert resp.status_code == 200
        assert resp.json()["stage"] == "paid"
