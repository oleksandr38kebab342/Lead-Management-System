"""Health / metrics routes."""

from fastapi import APIRouter
from prometheus_client import generate_latest, CONTENT_TYPE_LATEST
from starlette.responses import Response

from app.core.config import get_settings
from app.schemas.common import HealthResponse

router = APIRouter(tags=["system"])

settings = get_settings()


@router.get("/health", response_model=HealthResponse)
async def health():
    return HealthResponse(status="ok", version=settings.APP_VERSION)


@router.get("/metrics")
async def metrics():
    return Response(content=generate_latest(), media_type=CONTENT_TYPE_LATEST)
