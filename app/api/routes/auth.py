"""Auth routes — login, register."""

from fastapi import APIRouter

from app.api.deps import DbSession
from app.schemas.user import LoginRequest, TokenResponse, UserCreate, UserRead
from app.services.auth_service import AuthService

router = APIRouter(prefix="/auth", tags=["auth"])


@router.post("/register", response_model=UserRead, status_code=201)
async def register(data: UserCreate, db: DbSession):
    svc = AuthService(db)
    user = await svc.register(data)
    return user


@router.post("/login", response_model=TokenResponse)
async def login(data: LoginRequest, db: DbSession):
    svc = AuthService(db)
    _, token = await svc.authenticate(data.email, data.password)
    return TokenResponse(access_token=token)
