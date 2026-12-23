"""Lead routes — CRUD, stage transitions, activities, AI evaluation."""

import uuid

from fastapi import APIRouter, BackgroundTasks, Depends, Query

from app.api.deps import CurrentUser, DbSession, require_manager_or_admin
from app.core.rate_limiter import rate_limit
from app.schemas.lead import (
    ActivityCreate,
    ActivityRead,
    AIEvaluateRequest,
    AIEvaluateResponse,
    AIEvaluationRead,
    LeadCreate,
    LeadDetail,
    LeadRead,
    StageUpdateRequest,
    StageUpdateResponse,
)
from app.schemas.sale import TransferRequest, TransferResponse
from app.services.ai_service import AIService
from app.services.lead_service import LeadService
from app.services.transfer_service import TransferService

router = APIRouter(prefix="/api/leads", tags=["leads"])


# ── Create lead ───────────────────────────────────────────────────

@router.post(
    "",
    response_model=LeadRead,
    status_code=201,
    dependencies=[Depends(require_manager_or_admin)],
)
async def create_lead(data: LeadCreate, db: DbSession, user: CurrentUser):
    svc = LeadService(db)
    lead = await svc.create_lead(data, owner_id=user.id)
    return lead


# ── List leads ────────────────────────────────────────────────────

@router.get("", response_model=list[LeadRead])
async def list_leads(
    db: DbSession,
    user: CurrentUser,
    stage: str | None = Query(None),
    source: str | None = Query(None),
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
):
    svc = LeadService(db)
    leads = await svc.list_leads(stage=stage, source=source, limit=limit, offset=offset)
    return leads


# ── Get lead detail ───────────────────────────────────────────────

@router.get("/{lead_id}", response_model=LeadDetail)
async def get_lead(lead_id: uuid.UUID, db: DbSession, user: CurrentUser):
    svc = LeadService(db)
    lead = await svc.get_lead(lead_id)

    # Enrich with latest AI data
    ai_svc = AIService(db)
    latest = await ai_svc.get_latest_evaluation(lead_id)

    result = LeadDetail.model_validate(lead)
    if latest:
        result.latest_ai_score = float(latest.score)
        result.latest_ai_recommendation = latest.recommendation
    return result


# ── Update stage ──────────────────────────────────────────────────

@router.patch(
    "/{lead_id}/stage",
    response_model=StageUpdateResponse,
    dependencies=[Depends(require_manager_or_admin)],
)
async def update_stage(
    lead_id: uuid.UUID, data: StageUpdateRequest, db: DbSession, user: CurrentUser
):
    svc = LeadService(db)
    previous_stage = (await svc.get_lead(lead_id)).stage
    lead = await svc.update_stage(
        lead_id, data.to_stage.value, actor_id=data.actor_id or user.id, comment=data.comment
    )
    return StageUpdateResponse(
        id=lead.id,
        previous_stage=previous_stage,
        new_stage=lead.stage,
        updated_at=lead.updated_at,
    )


# ── Add activity ──────────────────────────────────────────────────

@router.post(
    "/{lead_id}/activities",
    response_model=ActivityRead,
    status_code=201,
    dependencies=[Depends(require_manager_or_admin)],
)
async def add_activity(
    lead_id: uuid.UUID, data: ActivityCreate, db: DbSession, user: CurrentUser
):
    svc = LeadService(db)
    activity = await svc.add_activity(lead_id, data, actor_id=user.id)
    return activity


# ── AI Evaluation ─────────────────────────────────────────────────

@router.post(
    "/{lead_id}/ai_evaluate",
    response_model=AIEvaluateResponse,
    dependencies=[Depends(require_manager_or_admin), Depends(rate_limit("RATE_LIMIT_AI_EVAL"))],
)
async def ai_evaluate(
    lead_id: uuid.UUID,
    data: AIEvaluateRequest,
    db: DbSession,
    user: CurrentUser,
    background_tasks: BackgroundTasks,
):
    lead_svc = LeadService(db)
    lead = await lead_svc.get_lead(lead_id)

    ai_svc = AIService(db)

    if data.sync:
        evaluation = await ai_svc.evaluate(lead, force_refresh=data.force_refresh)
        return AIEvaluateResponse(
            evaluation_id=evaluation.id,
            score=float(evaluation.score),
            recommendation=evaluation.recommendation,
            reason=evaluation.reason,
            model_version=evaluation.model_version,
            confidence=float(evaluation.confidence) if evaluation.confidence else None,
        )
    else:
        # Queue background evaluation
        from app.workers.ai_worker import run_ai_evaluation_background

        background_tasks.add_task(run_ai_evaluation_background, lead_id)
        return AIEvaluateResponse(
            evaluation_id=uuid.uuid4(),  # placeholder until evaluation completes
            score=0.0,
            recommendation="pending",
            reason="AI evaluation queued for background processing",
            model_version=ai_svc._get_model_version(),
            confidence=None,
        )


@router.get("/{lead_id}/ai_evaluations", response_model=list[AIEvaluationRead])
async def list_ai_evaluations(lead_id: uuid.UUID, db: DbSession, user: CurrentUser):
    ai_svc = AIService(db)
    return await ai_svc.get_evaluations(lead_id)


# ── Transfer to sales ────────────────────────────────────────────

@router.post(
    "/{lead_id}/transfer",
    response_model=TransferResponse,
    status_code=201,
    dependencies=[Depends(require_manager_or_admin), Depends(rate_limit("RATE_LIMIT_TRANSFER"))],
)
async def transfer_lead(
    lead_id: uuid.UUID, data: TransferRequest, db: DbSession, user: CurrentUser
):
    svc = TransferService(db)
    sale = await svc.transfer_to_sales(
        lead_id,
        actor_id=data.actor_id or user.id,
        assigned_to=data.assigned_to,
    )
    return TransferResponse(
        sale_id=sale.id,
        lead_id=sale.lead_id,
        lead_stage="transferred",
        message="Lead successfully transferred to sales",
    )
