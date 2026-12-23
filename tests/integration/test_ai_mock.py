"""The API talks to the bundled AI mock over real HTTP."""

import threading
from http.server import ThreadingHTTPServer

import pytest
from httpx import AsyncClient

from app.core.config import get_settings
from mock_ai.server import MODEL_VERSION, Handler


@pytest.fixture
def ai_mock(monkeypatch):
    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{server.server_address[1]}/api/evaluate"
    monkeypatch.setattr(get_settings(), "AI_SERVICE_URL", url)
    yield
    server.shutdown()
    server.server_close()


async def test_evaluation_uses_the_mock(client: AsyncClient, ai_mock):
    lead = await client.post("/api/leads", json={"source": "partner", "business_domain": "first"})
    resp = await client.post(f"/api/leads/{lead.json()['id']}/ai_evaluate", json={"sync": True})
    assert resp.status_code == 200
    assert resp.json()["model_version"] == MODEL_VERSION
    assert resp.json()["score"] == 0.6


async def test_status_and_retrain_reach_the_mock(admin_client: AsyncClient, ai_mock):
    status = await admin_client.get("/api/admin/ai/status")
    assert status.json()["healthy"] is True
    retrain = await admin_client.post("/api/admin/ai/retrain", json={})
    assert retrain.json()["status"] == "accepted"
