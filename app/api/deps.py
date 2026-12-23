"""FastAPI dependencies — DB session, current user, role checks."""

import uuid
from typing import Annotated

from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.security import decode_access_token
from app.models.user import User
from app.services.auth_service import AuthService

bearer_scheme = HTTPBearer()

DbSession = Annotated[AsyncSession, Depends(get_db)]


async def get_current_user(
    credentials: Annotated[HTTPAuthorizationCredentials, Depends(bearer_scheme)],
    db: DbSession,
) -> User:
    payload = decode_access_token(credentials.credentials)
    if not payload or "sub" not in payload:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid token")

    svc = AuthService(db)
    try:
        user = await svc.get_user(uuid.UUID(payload["sub"]))
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="User not found"
        ) from exc
    return user


CurrentUser = Annotated[User, Depends(get_current_user)]


def require_role(*roles: str):
    """Dependency factory — use as default value: `user: User = require_role("admin")`."""

    async def _check(user: CurrentUser) -> User:
        if user.role not in roles:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Required role(s): {', '.join(roles)}",
            )
        return user

    return Depends(_check)


# ── Pre-built role dependencies (use in `dependencies=[...]`) ─────

async def require_admin(user: CurrentUser) -> User:
    """Router/route-level dependency — requires admin role."""
    if user.role != "admin":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Admin role required",
        )
    return user


async def require_manager_or_admin(user: CurrentUser) -> User:
    """Router/route-level dependency — requires manager or admin role."""
    if user.role not in ("manager", "admin"):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Manager or admin role required",
        )
    return user


async def require_staff(user: CurrentUser) -> User:
    """Route-level dependency — any role except the read-only viewer."""
    if user.role not in ("manager", "sales", "admin"):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Manager, sales or admin role required",
        )
    return user


async def require_sales_or_admin(user: CurrentUser) -> User:
    """Router/route-level dependency — requires sales or admin role."""
    if user.role not in ("sales", "admin"):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Sales or admin role required",
        )
    return user
