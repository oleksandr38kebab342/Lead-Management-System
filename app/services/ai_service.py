"""AI evaluation service — external AI adapter with caching and budget guardrails."""

import hashlib
import time
import uuid
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any

import httpx
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from tenacity import retry, stop_after_attempt, wait_exponential

from app.core.config import get_settings
from app.core.exceptions import RateLimitError
from app.core.logging import get_logger
from app.core.metrics import (
    AI_ERRORS_TOTAL,
    AI_EVALUATION_DURATION,
    AI_EVALUATIONS_TOTAL,
    AI_SCORE_HISTOGRAM,
)
from app.models.ai_evaluation import AIEvaluation
from app.models.lead import Lead
from app.services.audit_service import AuditService

logger = get_logger(__name__)
settings = get_settings()


# ── In-memory budget tracking ────────────────────────────────────
# In production, use Redis for distributed tracking
_budget_tracker: dict[str, Any] = {
    "daily_spent_usd": 0.0,
    "monthly_spent_usd": 0.0,
    "daily_reset_date": None,
    "monthly_reset_date": None,
    "eval_count_today": 0,
    "eval_count_month": 0,
}

# ── In-memory cache (use Redis in production) ────────────────────
_ai_cache: dict[str, tuple[dict, datetime]] = {}


def _get_cache_key(lead_id: uuid.UUID, updated_at: datetime) -> str:
    """Generate cache key based on lead_id and updated_at timestamp."""
    key_str = f"{lead_id}:{updated_at.isoformat()}"
    return hashlib.sha256(key_str.encode()).hexdigest()


def _budget_allows(cost: float) -> tuple[bool, str | None]:
    """Would one more call costing `cost` stay within both limits? Records nothing."""
    _check_and_update_budget(0.0)  # reset counters on a new day or month
    for period, limit, name in (
        ("daily", settings.AI_DAILY_BUDGET_USD, "Daily"),
        ("monthly", settings.AI_MONTHLY_BUDGET_USD, "Monthly"),
    ):
        # Rounded so accumulated float error cannot refuse the last affordable call.
        if round(_budget_tracker[f"{period}_spent_usd"] + cost, 6) > limit:
            return False, f"{name} AI budget exceeded (${limit})"
    return True, None


def _check_and_update_budget(cost: float = 0.0) -> tuple[bool, str | None]:
    """
    Check if budget allows an evaluation and update tracking.
    Returns (allowed, reason_if_blocked).
    """
    now = datetime.now(UTC)

    # Reset daily counter if new day
    if _budget_tracker["daily_reset_date"] != now.date():
        _budget_tracker["daily_spent_usd"] = 0.0
        _budget_tracker["eval_count_today"] = 0
        _budget_tracker["daily_reset_date"] = now.date()

    # Reset monthly counter if new month
    current_month = (now.year, now.month)
    if _budget_tracker["monthly_reset_date"] != current_month:
        _budget_tracker["monthly_spent_usd"] = 0.0
        _budget_tracker["eval_count_month"] = 0
        _budget_tracker["monthly_reset_date"] = current_month

    # Check daily budget
    if _budget_tracker["daily_spent_usd"] + cost > settings.AI_DAILY_BUDGET_USD:
        return False, f"Daily AI budget exceeded (${settings.AI_DAILY_BUDGET_USD})"

    # Check monthly budget
    if _budget_tracker["monthly_spent_usd"] + cost > settings.AI_MONTHLY_BUDGET_USD:
        return False, f"Monthly AI budget exceeded (${settings.AI_MONTHLY_BUDGET_USD})"

    # Update spent amounts
    if cost > 0:
        _budget_tracker["daily_spent_usd"] += cost
        _budget_tracker["monthly_spent_usd"] += cost
        _budget_tracker["eval_count_today"] += 1
        _budget_tracker["eval_count_month"] += 1

    return True, None


def get_budget_status() -> dict[str, Any]:
    """Get current budget usage status."""
    now = datetime.now(UTC)

    # Ensure counters are current
    _check_and_update_budget(0.0)

    return {
        "daily": {
            "spent_usd": round(_budget_tracker["daily_spent_usd"], 2),
            "limit_usd": settings.AI_DAILY_BUDGET_USD,
            "remaining_usd": round(
                settings.AI_DAILY_BUDGET_USD - _budget_tracker["daily_spent_usd"], 2
            ),
            "eval_count": _budget_tracker["eval_count_today"],
        },
        "monthly": {
            "spent_usd": round(_budget_tracker["monthly_spent_usd"], 2),
            "limit_usd": settings.AI_MONTHLY_BUDGET_USD,
            "remaining_usd": round(
                settings.AI_MONTHLY_BUDGET_USD - _budget_tracker["monthly_spent_usd"], 2
            ),
            "eval_count": _budget_tracker["eval_count_month"],
        },
        "cost_per_eval_usd": settings.AI_COST_PER_EVAL_USD,
        "timestamp": now.isoformat(),
    }


# ── PII stripping (basic) ────────────────────────────────────────
def _strip_pii(text: str | None) -> str:
    """Basic PII redaction — replace emails, phones with placeholders."""
    if not text:
        return ""
    import re

    text = re.sub(r"[\w.+-]+@[\w-]+\.[\w.-]+", "[EMAIL]", text)
    text = re.sub(r"\+?\d[\d\-\s]{8,}\d", "[PHONE]", text)
    return text


def _truncate(text: str, max_len: int = 2000) -> str:
    return text[:max_len] if len(text) > max_len else text


def _build_ai_payload(lead: Lead) -> dict[str, Any]:
    """Build sanitized payload for AI service."""
    messages = []
    for act in (lead.activities or [])[-20:]:  # last 20 activities
        messages.append(
            {
                "role": "lead" if act.direction == "inbound" else "manager",
                "text": _truncate(_strip_pii(act.text)),
            }
        )

    return {
        "lead_id": str(lead.id),
        "source": lead.source,
        "stage": lead.stage,
        "activity_count": lead.activity_count,
        "business_domain": lead.business_domain,
        "last_messages": messages,
        "metadata": lead.metadata_ or {},
    }


class AIService:
    """Adapter around AI evaluation — can call external HTTP or run locally.

    Features:
    - Caching by (lead_id, updated_at) to avoid redundant AI calls
    - Budget guardrails (daily/monthly limits) to control costs
    - Fallback to heuristic scoring when external AI unavailable
    """

    def __init__(self, db: AsyncSession):
        self.db = db
        self.audit = AuditService(db)

    # ── Evaluate (with caching + budget) ─────────────────────────

    async def evaluate(
        self,
        lead: Lead,
        force_refresh: bool = False,
    ) -> AIEvaluation:
        """
        Evaluate a lead using AI service.

        Args:
            lead: The lead to evaluate
            force_refresh: If True, bypass cache and force new evaluation

        Returns:
            AIEvaluation object

        Raises:
            RateLimitError: If budget limits are exceeded
        """
        # Check cache first (unless force_refresh)
        cache_key = _get_cache_key(lead.id, lead.updated_at)

        if not force_refresh:
            cached = self._get_cached_result(cache_key)
            if cached:
                logger.debug("ai_cache_hit", lead_id=str(lead.id), cache_key=cache_key[:8])
                AI_EVALUATIONS_TOTAL.labels(mode="cached").inc()
                # Return existing evaluation if recent enough
                existing = await self.get_latest_evaluation(lead.id)
                if existing and self._is_evaluation_fresh(existing, lead):
                    return existing

        # Check budget before making external call
        allowed, reason = _budget_allows(settings.AI_COST_PER_EVAL_USD)
        if not allowed:
            logger.warning("ai_budget_exceeded", lead_id=str(lead.id), reason=reason)
            raise RateLimitError(reason)

        payload = _build_ai_payload(lead)
        start_time = time.time()
        mode = "sync"
        cost_incurred = 0.0

        try:
            raw = await self._call_ai(payload)
            cost_incurred = settings.AI_COST_PER_EVAL_USD
            # Update budget with actual cost
            _check_and_update_budget(cost_incurred)
        except Exception as exc:
            logger.error("ai_call_failed", lead_id=str(lead.id), error=str(exc))
            AI_ERRORS_TOTAL.labels(error_type="external_call").inc()
            # Fallback — use simple heuristic scoring (no cost)
            raw = self._fallback_score(lead)
            mode = "fallback"

        duration = time.time() - start_time
        AI_EVALUATION_DURATION.observe(duration)
        AI_EVALUATIONS_TOTAL.labels(mode=mode).inc()

        score_val = round(raw["score"], 2)
        AI_SCORE_HISTOGRAM.observe(score_val)

        evaluation = AIEvaluation(
            lead_id=lead.id,
            score=Decimal(str(score_val)),
            recommendation=raw["recommendation"],
            reason=raw["reason"],
            model_version=raw.get("model_version", settings.AI_MODEL_VERSION),
            confidence=Decimal(str(round(raw.get("confidence", 0.5), 2))),
            raw_response=raw,
        )
        self.db.add(evaluation)
        await self.db.flush()

        # Update cache
        self._set_cached_result(cache_key, raw)

        await self.audit.log(
            "ai_evaluation",
            evaluation.id,
            "ai_evaluated",
            payload={
                "lead_id": str(lead.id),
                "score": float(evaluation.score),
                "mode": mode,
                "cost_usd": cost_incurred,
                "cached": False,
            },
        )

        logger.info(
            "ai_evaluation_completed",
            lead_id=str(lead.id),
            score=float(evaluation.score),
            mode=mode,
            duration_ms=round(duration * 1000, 2),
            cost_usd=cost_incurred,
        )

        return evaluation

    def _is_evaluation_fresh(self, evaluation: AIEvaluation, lead: Lead) -> bool:
        """Check if existing evaluation is still valid for current lead state."""
        if not evaluation:
            return False

        eval_time = evaluation.created_at
        lead_time = lead.updated_at

        # Handle timezone-aware vs naive datetime comparison
        # (SQLite returns naive, PostgreSQL returns aware)
        if eval_time.tzinfo is None and lead_time.tzinfo is not None:
            lead_time = lead_time.replace(tzinfo=None)
        elif eval_time.tzinfo is not None and lead_time.tzinfo is None:
            eval_time = eval_time.replace(tzinfo=None)

        return eval_time >= lead_time

    def _get_cached_result(self, cache_key: str) -> dict | None:
        """Get cached AI result if exists and not expired."""
        if cache_key not in _ai_cache:
            return None

        result, timestamp = _ai_cache[cache_key]
        ttl = timedelta(seconds=settings.AI_CACHE_TTL_SECONDS)

        if datetime.now(UTC) - timestamp > ttl:
            # Cache expired
            del _ai_cache[cache_key]
            return None

        return result

    def _set_cached_result(self, cache_key: str, result: dict) -> None:
        """Cache AI result with timestamp."""
        _ai_cache[cache_key] = (result, datetime.now(UTC))

        # Simple cache eviction: remove oldest entries if cache too large
        max_cache_size = 1000
        if len(_ai_cache) > max_cache_size:
            # Remove oldest 20%
            sorted_keys = sorted(
                _ai_cache.keys(),
                key=lambda k: _ai_cache[k][1],
            )
            for key in sorted_keys[:int(max_cache_size * 0.2)]:
                del _ai_cache[key]

    # ── External HTTP call with retries ──────────────────────────

    @retry(
        stop=stop_after_attempt(3),
        wait=wait_exponential(multiplier=1, min=1, max=10),
        reraise=True,
    )
    async def _call_ai(self, payload: dict) -> dict:
        """Call external AI service. Falls back to heuristic on failure."""
        async with httpx.AsyncClient(timeout=settings.AI_SERVICE_TIMEOUT) as client:
            resp = await client.post(settings.AI_SERVICE_URL, json=payload)
            resp.raise_for_status()
            return resp.json()

    # ── Fallback heuristic (when external AI unavailable) ────────

    @staticmethod
    def _fallback_score(lead: Lead) -> dict:
        """Simple rule-based scoring when AI service is down."""
        score = 0.3
        if lead.activity_count >= 5:
            score += 0.2
        if lead.activity_count >= 10:
            score += 0.1
        if lead.business_domain:
            score += 0.2
        if lead.source == "partner":
            score += 0.1

        score = min(score, 1.0)

        if score >= 0.6 and lead.business_domain:
            rec = "transfer_to_sales"
        elif score >= 0.4:
            rec = "nurture"
        else:
            rec = "wait"

        return {
            "score": score,
            "recommendation": rec,
            "reason": f"Heuristic score based on activity_count={lead.activity_count}, "
                      f"domain={lead.business_domain}, source={lead.source}",
            "model_version": f"{settings.AI_MODEL_VERSION}-fallback",
            "confidence": 0.5,
        }

    # ── History ───────────────────────────────────────────────────

    async def get_evaluations(self, lead_id: uuid.UUID) -> list[AIEvaluation]:
        result = await self.db.execute(
            select(AIEvaluation)
            .where(AIEvaluation.lead_id == lead_id)
            .order_by(AIEvaluation.created_at.desc())
        )
        return list(result.scalars().all())

    async def get_latest_evaluation(self, lead_id: uuid.UUID) -> AIEvaluation | None:
        result = await self.db.execute(
            select(AIEvaluation)
            .where(AIEvaluation.lead_id == lead_id)
            .order_by(AIEvaluation.created_at.desc())
            .limit(1)
        )
        return result.scalar_one_or_none()

    async def get_total_evaluations_count(self) -> int:
        result = await self.db.execute(select(func.count(AIEvaluation.id)))
        return result.scalar_one()

    # ── Status ────────────────────────────────────────────────────

    async def health_check(self) -> dict:
        """Check AI service health."""
        try:
            async with httpx.AsyncClient(timeout=5) as client:
                resp = await client.get(settings.AI_SERVICE_URL.replace("/evaluate", "/health"))
                healthy = resp.status_code == 200
        except Exception:
            healthy = False

        return {
            "model_version": settings.AI_MODEL_VERSION,
            "healthy": healthy,
        }

    def _get_model_version(self) -> str:
        return settings.AI_MODEL_VERSION

    # ── Retrain trigger ───────────────────────────────────────────

    async def trigger_retrain(
        self, reason: str = "manual", requested_by: str | None = None
    ) -> dict:
        """Trigger model retrain via AI service API."""
        try:
            async with httpx.AsyncClient(timeout=settings.AI_SERVICE_TIMEOUT) as client:
                resp = await client.post(
                    settings.AI_SERVICE_URL.replace("/evaluate", "/retrain"),
                    json={"reason": reason, "requested_by": requested_by},
                )
                if resp.status_code == 200:
                    data = resp.json()
                    return {
                        "status": "accepted",
                        "message": data.get("message", "Retrain triggered successfully"),
                        "model_version": data.get("model_version", settings.AI_MODEL_VERSION),
                    }
                return {
                    "status": "error",
                    "message": f"AI service returned status {resp.status_code}",
                    "model_version": settings.AI_MODEL_VERSION,
                }
        except Exception as exc:
            logger.warning("retrain_trigger_failed", error=str(exc))
            return {
                "status": "unavailable",
                "message": f"AI service unreachable: {exc}",
                "model_version": settings.AI_MODEL_VERSION,
            }
