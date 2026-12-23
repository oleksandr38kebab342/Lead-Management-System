"""The leads_by_stage gauge reflects the database."""

from unittest.mock import patch

from httpx import AsyncClient
from sqlalchemy.exc import OperationalError


async def test_leads_by_stage(client: AsyncClient):
    first = (await client.post("/api/leads", json={"source": "manual"})).json()["id"]
    await client.post("/api/leads", json={"source": "manual"})
    await client.patch(f"/api/leads/{first}/stage", json={"to_stage": "contacted"})

    text = (await client.get("/metrics")).text
    assert 'leads_by_stage{stage="new"} 1.0' in text
    assert 'leads_by_stage{stage="contacted"} 1.0' in text
    assert 'leads_by_stage{stage="lost"} 0.0' in text


async def test_metrics_survive_a_database_failure(client: AsyncClient):
    await client.get("/metrics")
    error = OperationalError("SELECT", {}, Exception("database is down"))
    with patch("app.services.lead_service.LeadService.count_by_stage", side_effect=error):
        resp = await client.get("/metrics")
    assert resp.status_code == 200
    assert "http_requests_total" in resp.text
    assert 'leads_by_stage{stage="new"}' not in resp.text
