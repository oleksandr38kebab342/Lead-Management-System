"""Result caching and the spending limit of AI evaluation."""

from unittest.mock import AsyncMock, patch

import pytest
from httpx import AsyncClient

from app.core.config import get_settings
from app.services import ai_service

ANSWER = {"score": 0.7, "recommendation": "nurture", "reason": "test", "model_version": "t"}


@pytest.fixture(autouse=True)
def clean_ai_state(monkeypatch):
    monkeypatch.setattr(ai_service, "_ai_cache", {})
    monkeypatch.setattr(
        ai_service,
        "_budget_tracker",
        dict.fromkeys(ai_service._budget_tracker, 0) | {"daily_reset_date": None},
    )


async def _lead(client: AsyncClient) -> str:
    return (await client.post("/api/leads", json={"source": "manual"})).json()["id"]


async def test_repeat_evaluation_is_cached(client: AsyncClient):
    url = f"/api/leads/{await _lead(client)}/ai_evaluate"
    with patch.object(ai_service.AIService, "_call_ai", AsyncMock(return_value=ANSWER)) as call:
        first = await client.post(url, json={})
        second = await client.post(url, json={})
        assert call.await_count == 1
        assert first.json()["evaluation_id"] == second.json()["evaluation_id"]

        await client.post(url, json={"force_refresh": True})
        assert call.await_count == 2


@pytest.mark.parametrize(("budget", "paid_calls"), [(0.0, 0), (0.1, 2)])
async def test_budget_is_never_exceeded(client: AsyncClient, monkeypatch, budget, paid_calls):
    monkeypatch.setattr(get_settings(), "AI_DAILY_BUDGET_USD", budget)
    monkeypatch.setattr(get_settings(), "AI_COST_PER_EVAL_USD", 0.05)
    url = f"/api/leads/{await _lead(client)}/ai_evaluate"
    with patch.object(ai_service.AIService, "_call_ai", AsyncMock(return_value=ANSWER)) as call:
        codes = [
            (await client.post(url, json={"force_refresh": True})).status_code for _ in range(3)
        ]
    assert call.await_count == paid_calls
    assert codes == [200] * paid_calls + [429] * (3 - paid_calls)
