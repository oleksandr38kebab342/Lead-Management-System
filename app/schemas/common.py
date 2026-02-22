"""Common / shared schemas."""

import uuid
from datetime import datetime

from pydantic import BaseModel


class OrmBase(BaseModel):
    model_config = {"from_attributes": True}


class Message(BaseModel):
    detail: str


class HealthResponse(BaseModel):
    status: str = "ok"
    version: str
    database: str = "ok"
