"""Rate limits applied to real routes."""

import uuid

from httpx import AsyncClient

from app.core.config import get_settings


async def test_login_is_rate_limited(client: AsyncClient):
    wrong = {"email": "manager@test.com", "password": "wrong-password"}
    for _ in range(5):
        assert (await client.post("/auth/login", json=wrong)).status_code == 400

    # Even the right password is refused once the limit is reached.
    resp = await client.post(
        "/auth/login", json={"email": "manager@test.com", "password": "password123"}
    )
    assert resp.status_code == 429
    assert resp.headers["Retry-After"] == "60"


async def test_quota_is_per_route_not_per_lead(client: AsyncClient, monkeypatch):
    monkeypatch.setattr(get_settings(), "RATE_LIMIT_TRANSFER", "2/minute")
    codes = [
        (await client.post(f"/api/leads/{uuid.uuid4()}/transfer", json={})).status_code
        for _ in range(3)
    ]
    assert codes == [404, 404, 429]
