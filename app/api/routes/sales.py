"""Sales routes."""

import uuid

from fastapi import APIRouter, Depends, Query

from app.api.deps import CurrentUser, DbSession, require_staff
from app.schemas.sale import SaleRead, SaleStageUpdateRequest
from app.services.transfer_service import TransferService

router = APIRouter(prefix="/api/sales", tags=["sales"])


@router.get("/{sale_id}", response_model=SaleRead)
async def get_sale(sale_id: uuid.UUID, db: DbSession, user: CurrentUser):
    svc = TransferService(db)
    return await svc.get_sale(sale_id)


@router.get("", response_model=list[SaleRead])
async def list_sales(
    db: DbSession,
    user: CurrentUser,
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
):
    svc = TransferService(db)
    return await svc.list_sales(limit=limit, offset=offset)


@router.patch(
    "/{sale_id}/stage",
    response_model=SaleRead,
    dependencies=[Depends(require_staff)],
)
async def update_sale_stage(
    sale_id: uuid.UUID,
    data: SaleStageUpdateRequest,
    db: DbSession,
    user: CurrentUser,
):
    """Update sales pipeline stage (new → kyc → agreement → paid)."""
    svc = TransferService(db)
    return await svc.update_sale_stage(
        sale_id, data.to_stage, actor_id=user.id, comment=data.comment
    )
