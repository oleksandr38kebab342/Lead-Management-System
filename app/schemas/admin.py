"""Admin / AI status schemas."""

from typing import Any

from pydantic import BaseModel


class AIStatusResponse(BaseModel):
    model_version: str
    healthy: bool
    last_updated: str | None = None
    total_evaluations: int = 0


class AIRetrainRequest(BaseModel):
    reason: str = "manual retrain"


class AIRetrainResponse(BaseModel):
    status: str
    message: str
    model_version: str | None = None


# ── Budget schemas ───────────────────────────────────────────────

class BudgetPeriodInfo(BaseModel):
    spent_usd: float
    limit_usd: float
    remaining_usd: float
    eval_count: int


class AIBudgetStatusResponse(BaseModel):
    daily: BudgetPeriodInfo
    monthly: BudgetPeriodInfo
    cost_per_eval_usd: float
    timestamp: str


# ── Cleanup / Retention schemas ──────────────────────────────────

class CleanupOperationResult(BaseModel):
    type: str
    count: int = 0
    cutoff_date: str
    dry_run: bool


class CleanupRequest(BaseModel):
    dry_run: bool = True  # Default to dry-run for safety


class CleanupResponse(BaseModel):
    timestamp: str
    dry_run: bool
    operations: list[CleanupOperationResult]


class RetentionStatsCategory(BaseModel):
    total: int
    older_than_retention: int
    retention_days: int


class RetentionStatsResponse(BaseModel):
    ai_evaluations: RetentionStatsCategory
    lead_activities: RetentionStatsCategory
    pii_anonymization_days: int
