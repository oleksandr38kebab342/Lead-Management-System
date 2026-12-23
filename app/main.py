"""FastAPI application factory."""

import time
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.api.routes import admin, auth, health, leads, sales, webhooks
from app.core.config import get_settings
from app.core.exceptions import AppError
from app.core.logging import get_logger, setup_logging
from app.core.metrics import APP_INFO, HTTP_REQUEST_DURATION, HTTP_REQUESTS_TOTAL
from app.core.rate_limiter import get_rate_limiter, set_rate_limiter

settings = get_settings()
logger = get_logger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI):
    setup_logging()
    APP_INFO.info({
        "version": settings.APP_VERSION,
        "environment": settings.APP_ENV,
    })
    logger.info("application_starting", version=settings.APP_VERSION)
    yield
    logger.info("application_shutting_down")
    await get_rate_limiter().close()
    set_rate_limiter(None)


def create_app() -> FastAPI:
    app = FastAPI(
        title=settings.APP_TITLE,
        version=settings.APP_VERSION,
        lifespan=lifespan,
        docs_url="/docs",
        redoc_url="/redoc",
        openapi_url="/openapi.json",
    )

    # ── CORS ──────────────────────────────────────────────────────
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    # ── HTTP metrics middleware ────────────────────────────────────
    @app.middleware("http")
    async def metrics_middleware(request: Request, call_next):
        start = time.time()
        response = await call_next(request)
        duration = time.time() - start

        # Normalize path to avoid high-cardinality labels
        path = request.url.path
        for prefix in ("/api/leads/", "/api/sales/", "/api/admin/"):
            if path.startswith(prefix) and len(path) > len(prefix):
                # Replace UUIDs with placeholder
                parts = path.split("/")
                parts = ["{id}" if len(p) == 36 and "-" in p else p for p in parts]
                path = "/".join(parts)
                break

        HTTP_REQUESTS_TOTAL.labels(
            method=request.method,
            endpoint=path,
            status_code=response.status_code,
        ).inc()
        HTTP_REQUEST_DURATION.labels(
            method=request.method,
            endpoint=path,
        ).observe(duration)

        return response

    # ── Global exception handler for AppError ─────────────────────
    @app.exception_handler(AppError)
    async def app_error_handler(request: Request, exc: AppError):
        logger.warning(
            "app_error",
            status_code=exc.status_code,
            message=exc.message,
            path=str(request.url),
        )
        body = {"detail": exc.message}
        if exc.detail:
            body["error_detail"] = exc.detail
        return JSONResponse(status_code=exc.status_code, content=body)

    # ── Routes ────────────────────────────────────────────────────
    app.include_router(health.router)
    app.include_router(auth.router)
    app.include_router(leads.router)
    app.include_router(sales.router)
    app.include_router(admin.router)
    app.include_router(webhooks.router)

    return app


app = create_app()
