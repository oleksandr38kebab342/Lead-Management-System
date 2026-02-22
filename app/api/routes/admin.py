"""Admin / AI management routes."""

from fastapi import APIRouter, Depends

from app.api.deps import CurrentUser, DbSession, require_admin
from app.schemas.admin import (
    AIBudgetStatusResponse,
    AIRetrainRequest,
    AIRetrainResponse,
    AIStatusResponse,
    CleanupRequest,
    CleanupResponse,
    RetentionStatsResponse,
)
from app.services.ai_service import AIService, get_budget_status
from app.services.cleanup_service import CleanupService

router = APIRouter(
    prefix="/api/admin",
    tags=["admin"],
    dependencies=[Depends(require_admin)],
)


@router.get("/ai/status", response_model=AIStatusResponse)
async def ai_status(db: DbSession, user: CurrentUser):
    ai_svc = AIService(db)
    health = await ai_svc.health_check()
    total = await ai_svc.get_total_evaluations_count()
    return AIStatusResponse(
        model_version=health["model_version"],
        healthy=health["healthy"],
        total_evaluations=total,
    )


@router.post("/ai/retrain", response_model=AIRetrainResponse)
async def ai_retrain(data: AIRetrainRequest, db: DbSession, user: CurrentUser):
    """Trigger AI model retrain (optional). Sends a request to the AI service."""
    ai_svc = AIService(db)
    result = await ai_svc.trigger_retrain(reason=data.reason, requested_by=str(user.id))
    return AIRetrainResponse(**result)


@router.get("/ai/budget", response_model=AIBudgetStatusResponse)
async def ai_budget_status(user: CurrentUser):
    """Get current AI budget usage status (daily/monthly limits)."""
    return AIBudgetStatusResponse(**get_budget_status())


@router.get("/retention/stats", response_model=RetentionStatsResponse)
async def retention_stats(db: DbSession, user: CurrentUser):
    """Get data retention statistics — how many records are older than retention period."""
    cleanup_svc = CleanupService(db)
    stats = await cleanup_svc.get_retention_stats()
    return RetentionStatsResponse(**stats)


@router.post("/retention/cleanup", response_model=CleanupResponse)
async def run_cleanup(data: CleanupRequest, db: DbSession, user: CurrentUser):
    """
    Run data cleanup operations.
    
    By default runs in dry_run mode — shows what would be deleted without actually deleting.
    Set dry_run=false to perform actual cleanup.
    
    Operations:
    - Delete old AI evaluations (keeps latest per lead)
    - Delete old lead activities for terminal leads
    - Anonymize PII in old activities
    """
    cleanup_svc = CleanupService(db)
    result = await cleanup_svc.run_full_cleanup(dry_run=data.dry_run)
    return CleanupResponse(**result)
