"""Self-registration cannot pick a role; roles are granted only through the CLI."""

import uuid

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.cli import CliError, create_admin, set_role
from app.core.security import create_access_token, verify_password
from app.services.auth_service import AuthService

ADMIN_ENV = {"ADMIN_EMAIL": "root@example.com", "ADMIN_PASSWORD": "a-test-password"}


async def _register(client: AsyncClient, **extra):
    body = {"name": "Someone", "email": "someone@example.com", "password": "secret123", **extra}
    return await client.post("/auth/register", json=body)


class TestSelfRegistration:
    @pytest.mark.parametrize("requested", ["admin", "manager", "sales", None])
    async def test_always_gets_viewer(self, client: AsyncClient, requested):
        extra = {"role": requested} if requested else {}
        resp = await _register(client, **extra)
        assert resp.status_code == 201
        assert resp.json()["role"] == "viewer"

    async def test_viewer_is_read_only(self, client: AsyncClient):
        lead_id = (await client.post("/api/leads", json={"source": "manual"})).json()["id"]
        user = (await _register(client, role="admin")).json()
        token = create_access_token({"sub": user["id"], "role": user["role"]})
        headers = {"Authorization": f"Bearer {token}"}

        assert (await client.get("/api/leads", headers=headers)).status_code == 200
        forbidden = [
            ("POST", "/api/leads", {"source": "manual"}),
            ("PATCH", f"/api/leads/{lead_id}/stage", {"to_stage": "contacted"}),
            ("POST", f"/api/leads/{lead_id}/transfer", {}),
            ("PATCH", f"/api/sales/{uuid.uuid4()}/stage", {"to_stage": "kyc"}),
            ("GET", "/api/admin/ai/status", None),
        ]
        for method, url, body in forbidden:
            resp = await client.request(method, url, json=body, headers=headers)
            assert resp.status_code == 403, (method, url)

    async def test_password_over_72_bytes_is_rejected_not_a_crash(self, client: AsyncClient):
        assert (await _register(client, password="я" * 37)).status_code == 422
        resp = await client.post(
            "/auth/login", json={"email": "manager@test.com", "password": "x" * 100}
        )
        assert resp.status_code == 400


class TestCli:
    async def test_create_admin_is_idempotent(self, db_session: AsyncSession):
        assert "created" in await create_admin(db_session, ADMIN_ENV)
        assert "already exists" in await create_admin(db_session, ADMIN_ENV)
        user = await AuthService(db_session).get_user_by_email(ADMIN_ENV["ADMIN_EMAIL"])
        assert user.role == "admin"
        assert verify_password(ADMIN_ENV["ADMIN_PASSWORD"], user.hashed_password)

    async def test_create_admin_needs_environment(self, db_session: AsyncSession):
        with pytest.raises(CliError, match="ADMIN_EMAIL"):
            await create_admin(db_session, {})

    async def test_invalid_password_is_not_echoed(self, db_session: AsyncSession):
        with pytest.raises(CliError) as error:
            await create_admin(db_session, {**ADMIN_ENV, "ADMIN_PASSWORD": "abc12"})
        assert "abc12" not in str(error.value)

    async def test_create_admin_does_not_promote_existing_user(
        self, db_session: AsyncSession, test_user
    ):
        with pytest.raises(CliError, match="already registered"):
            await create_admin(db_session, {**ADMIN_ENV, "ADMIN_EMAIL": test_user.email})
        assert test_user.role == "manager"

    async def test_set_role(self, db_session: AsyncSession, test_user):
        await set_role(db_session, test_user.email, "sales")
        assert test_user.role == "sales"
        with pytest.raises(CliError):
            await set_role(db_session, "nobody@example.com", "admin")
