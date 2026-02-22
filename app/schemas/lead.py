"""Lead schemas."""

import uuid
from datetime import datetime
from enum import Enum
from typing import Any

from pydantic import BaseModel, Field

from app.schemas.common import OrmBase


class LeadSource(str, Enum):
    scanner = "scanner"
    partner = "partner"
    manual = "manual"


class BusinessDomain(str, Enum):
    first = "first"
    second = "second"
    third = "third"


class ColdStage(str, Enum):
    new = "new"
    contacted = "contacted"
    qualified = "qualified"
    transferred = "transferred"
    lost = "lost"


class LeadCreate(BaseModel):
    source: LeadSource
    business_domain: BusinessDomain | None = None
    metadata: dict[str, Any] | None = Field(None, alias="metadata")


class LeadRead(OrmBase):
    id: uuid.UUID
    source: str
    business_domain: str | None = None
    stage: str
    activity_count: int
    owner_id: uuid.UUID
    metadata: dict[str, Any] | None = Field(None, validation_alias="metadata_")
    created_at: datetime
    updated_at: datetime

    # Nested
    latest_ai_score: float | None = None
    latest_ai_recommendation: str | None = None


class LeadDetail(LeadRead):
    activities: list["ActivityRead"] = []
    ai_evaluations: list["AIEvaluationRead"] = []


class StageUpdateRequest(BaseModel):
    to_stage: ColdStage
    comment: str | None = None
    actor_id: uuid.UUID | None = None


class StageUpdateResponse(OrmBase):
    id: uuid.UUID
    previous_stage: str
    new_stage: str
    updated_at: datetime


# ── Activity schemas ──────────────────────────────────────────────

class ActivityType(str, Enum):
    message = "message"
    call = "call"
    note = "note"


class ActivityDirection(str, Enum):
    inbound = "inbound"
    outbound = "outbound"


class ActivityCreate(BaseModel):
    type: ActivityType
    direction: ActivityDirection
    text: str | None = None


class ActivityRead(OrmBase):
    id: uuid.UUID
    lead_id: uuid.UUID
    type: str
    direction: str
    text: str | None = None
    actor_id: uuid.UUID | None = None
    created_at: datetime


# ── AI Evaluation schemas ────────────────────────────────────────

class AIEvaluationRead(OrmBase):
    id: uuid.UUID
    lead_id: uuid.UUID
    score: float
    recommendation: str
    reason: str
    model_version: str
    confidence: float | None = None
    raw_response: dict | None = None
    created_at: datetime


class AIEvaluateRequest(BaseModel):
    sync: bool = True
    force_refresh: bool = False  # Bypass cache and force new AI evaluation


class AIEvaluateResponse(BaseModel):
    evaluation_id: uuid.UUID
    score: float
    recommendation: str
    reason: str
    model_version: str
    confidence: float | None = None


# Resolve forward refs
LeadDetail.model_rebuild()
