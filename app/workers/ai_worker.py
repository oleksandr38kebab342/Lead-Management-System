"""Background worker for async AI evaluation tasks."""

import asyncio
import uuid

from app.core.database import async_session_factory
from app.core.logging import get_logger, setup_logging
from app.core.metrics import AI_EVALUATIONS_TOTAL
from app.services.ai_service import AIService
from app.services.lead_service import LeadService

logger = get_logger(__name__)


async def run_ai_evaluation(lead_id: uuid.UUID) -> None:
    """Run AI evaluation in background — called by task queue or scheduler."""
    setup_logging()
    async with async_session_factory() as session:
        try:
            lead_svc = LeadService(session)
            lead = await lead_svc.get_lead(lead_id)

            ai_svc = AIService(session)
            evaluation = await ai_svc.evaluate(lead)

            await session.commit()
            AI_EVALUATIONS_TOTAL.labels(mode="async").inc()
            logger.info(
                "background_ai_evaluation_complete",
                lead_id=str(lead_id),
                score=float(evaluation.score),
            )
        except Exception as exc:
            await session.rollback()
            logger.error(
                "background_ai_evaluation_failed",
                lead_id=str(lead_id),
                error=str(exc),
            )
            raise


async def run_ai_evaluation_background(lead_id: uuid.UUID) -> None:
    """Async wrapper for FastAPI BackgroundTasks.

    BackgroundTasks calls sync functions in a thread pool, but we need
    the async context. This wrapper is registered as an async background task.
    """
    await run_ai_evaluation(lead_id)


# Entry point for simple standalone worker
if __name__ == "__main__":
    import sys

    if len(sys.argv) < 2:
        print("Usage: python -m app.workers.ai_worker <lead_uuid>")
        sys.exit(1)
    asyncio.run(run_ai_evaluation(uuid.UUID(sys.argv[1])))
