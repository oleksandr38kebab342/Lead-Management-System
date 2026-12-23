"""Webhook routes — external integrations can push leads."""

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select

from app.api.deps import DbSession, require_webhook_key
from app.models.user import User
from app.schemas.lead import LeadCreate, LeadRead
from app.services.lead_service import LeadService

router = APIRouter(
    prefix="/api/webhooks",
    tags=["webhooks"],
    dependencies=[Depends(require_webhook_key)],
)


@router.post("/lead_created", response_model=LeadRead, status_code=201)
async def webhook_lead_created(data: LeadCreate, db: DbSession):
    """
    External services push new leads here, authenticated with the X-API-Key header.
    The lead is owned by the oldest admin account.
    """
    result = await db.execute(
        select(User).where(User.role == "admin").order_by(User.created_at).limit(1)
    )
    admin = result.scalar_one_or_none()
    if not admin:
        raise HTTPException(status_code=503, detail="No admin user exists yet")

    return await LeadService(db).create_lead(data, owner_id=admin.id)
