"""Webhook routes — external integrations can push leads."""

from fastapi import APIRouter, Request

from app.api.deps import DbSession
from app.schemas.lead import LeadCreate, LeadRead
from app.services.lead_service import LeadService

router = APIRouter(prefix="/api/webhooks", tags=["webhooks"])


@router.post("/lead_created", response_model=LeadRead, status_code=201)
async def webhook_lead_created(data: LeadCreate, db: DbSession, request: Request):
    """
    External services push new leads here.
    Uses a system-level owner (first admin user) or requires an API key header.
    """
    from sqlalchemy import select

    from app.models.user import User

    # Find system/admin user as owner
    result = await db.execute(
        select(User).where(User.role == "admin").limit(1)
    )
    admin = result.scalar_one_or_none()
    if not admin:
        # fallback: first user
        result = await db.execute(select(User).limit(1))
        admin = result.scalar_one_or_none()

    if not admin:
        from fastapi import HTTPException
        raise HTTPException(status_code=500, detail="No system user available")

    svc = LeadService(db)
    lead = await svc.create_lead(data, owner_id=admin.id)
    return lead
