"""Sale schemas."""

import uuid
from datetime import datetime

from pydantic import BaseModel, Field

from app.schemas.common import OrmBase


class TransferRequest(BaseModel):
    assigned_to: uuid.UUID | None = None
    actor_id: uuid.UUID | None = None


class TransferResponse(BaseModel):
    sale_id: uuid.UUID
    lead_id: uuid.UUID
    lead_stage: str
    message: str


class SaleRead(OrmBase):
    id: uuid.UUID
    lead_id: uuid.UUID
    assigned_to: uuid.UUID | None = None
    stage: str
    created_at: datetime
    updated_at: datetime


class SaleStageUpdateRequest(BaseModel):
    to_stage: str
    comment: str | None = None
