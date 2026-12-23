"""User / Auth schemas."""

import uuid
from datetime import datetime
from enum import StrEnum

from pydantic import BaseModel, EmailStr, Field, field_validator

from app.schemas.common import OrmBase


class UserRole(StrEnum):
    manager = "manager"
    sales = "sales"
    admin = "admin"
    viewer = "viewer"  # read-only; what self-registration gets


class UserCreate(BaseModel):
    name: str = Field(..., min_length=1, max_length=255)
    email: EmailStr
    password: str = Field(..., min_length=6, max_length=128)

    @field_validator("password")
    @classmethod
    def password_fits_bcrypt(cls, value: str) -> str:
        if len(value.encode("utf-8")) > 72:
            raise ValueError("password must be at most 72 bytes")
        return value


class UserRead(OrmBase):
    id: uuid.UUID
    name: str
    email: str
    role: str
    last_login: datetime | None = None
    created_at: datetime


class LoginRequest(BaseModel):
    email: EmailStr
    password: str


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
