"""Health / metrics routes."""

from fastapi import APIRouter
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest
from sqlalchemy.exc import SQLAlchemyError
from starlette.responses import Response

from app.api.deps import DbSession
from app.core.config import get_settings
from app.core.logging import get_logger
from app.core.metrics import LEADS_BY_STAGE
from app.schemas.common import HealthResponse
from app.services.lead_service import LeadService

router = APIRouter(tags=["system"])

settings = get_settings()
logger = get_logger(__name__)


@router.get("/health", response_model=HealthResponse)
async def health():
    return HealthResponse(status="ok", version=settings.APP_VERSION)


@router.get("/metrics")
async def metrics(db: DbSession):
    # Read from the database on each scrape, so the gauge survives restarts and
    # is the same whichever process answers.
    try:
        for stage, count in (await LeadService(db).count_by_stage()).items():
            LEADS_BY_STAGE.labels(stage=stage).set(count)
    except (SQLAlchemyError, OSError) as exc:
        # The other metrics must stay available; drop the stale gauge values.
        await db.rollback()
        LEADS_BY_STAGE.clear()
        logger.warning("leads_by_stage_unavailable", error=str(exc))
    return Response(content=generate_latest(), media_type=CONTENT_TYPE_LATEST)
