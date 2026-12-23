"""The lead webhook requires the shared API key."""

import pytest
from httpx import AsyncClient

from app.core.config import get_settings

URL = "/api/webhooks/lead_created"
KEY = "test-webhook-key"
LEAD = {"source": "partner", "business_domain": "first"}


@pytest.fixture
def webhook_key(monkeypatch):
    monkeypatch.setattr(get_settings(), "WEBHOOK_API_KEY", KEY)


async def test_disabled_without_configured_key(client: AsyncClient, monkeypatch):
    monkeypatch.setattr(get_settings(), "WEBHOOK_API_KEY", "")
    resp = await client.post(URL, json=LEAD, headers={"X-API-Key": ""})
    assert resp.status_code == 503


@pytest.mark.parametrize("headers", [{}, {"X-API-Key": "wrong"}, {"X-API-Key": KEY + "x"}])
async def test_rejects_missing_or_wrong_key(client: AsyncClient, webhook_key, headers):
    # The client fixture also sends a valid user JWT: it must not be enough.
    assert (await client.post(URL, json=LEAD, headers=headers)).status_code == 401
    assert (await client.get("/api/leads")).json() == []


async def test_creates_lead_owned_by_admin(client: AsyncClient, webhook_key, test_admin):
    resp = await client.post(URL, json=LEAD, headers={"X-API-Key": KEY})
    assert resp.status_code == 201
    assert resp.json()["owner_id"] == str(test_admin.id)


async def test_needs_an_admin_to_own_the_lead(client: AsyncClient, webhook_key):
    resp = await client.post(URL, json=LEAD, headers={"X-API-Key": KEY})
    assert resp.status_code == 503
