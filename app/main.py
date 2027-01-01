"""FastAPI application entry point.

Run locally with:
    uvicorn app.main:app --reload
"""

from __future__ import annotations

import logging
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import FileResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles

from . import __version__
from .api.patients import router as patients_router
from .config import get_settings
from .database import SessionLocal, init_db
from .errors import install_exception_handlers, ok
from .seed import seed_demo_patients
from .voice.webhook import router as voice_router

BASE_DIR = Path(__file__).resolve().parent.parent
STATIC_DIR = BASE_DIR / "static"

logger = logging.getLogger("app")


def configure_logging(level: str) -> None:
    """Log to stdout so hosts like Render/Railway capture everything."""
    logging.basicConfig(
        level=getattr(logging, level.upper(), logging.INFO),
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
        force=True,
    )
    # Webhook/tool payloads contain caller data, so keep access logs at INFO
    # but quiet the noisy HTTP client loggers.
    logging.getLogger("httpx").setLevel(logging.WARNING)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    settings = get_settings()
    configure_logging(settings.log_level)
    init_db()
    if settings.seed_demo_data:
        with SessionLocal() as db:
            seed_demo_patients(db)
    logger.info(
        "%s %s started (environment=%s, database=%s)",
        settings.app_name,
        __version__,
        settings.environment,
        settings.database_url.split("://", 1)[0],
    )
    yield


def create_app() -> FastAPI:
    settings = get_settings()

    app = FastAPI(
        title=settings.app_name,
        version=__version__,
        description=(
            "REST API, database and Vapi webhook behind a phone agent that registers "
            "U.S. patients conversationally. All API responses use the envelope "
            '{"data": ..., "error": null} or {"data": null, "error": {...}}.'
        ),
        lifespan=lifespan,
    )
    install_exception_handlers(app)
    app.include_router(patients_router)
    app.include_router(voice_router)

    @app.get("/", include_in_schema=False)
    def root() -> RedirectResponse:
        return RedirectResponse(url="/dashboard")

    @app.get("/health", tags=["system"])
    def health() -> dict:
        return ok({"status": "ok", "service": settings.app_name, "version": __version__})

    if STATIC_DIR.is_dir():
        app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")

        @app.get("/dashboard", include_in_schema=False)
        def dashboard() -> FileResponse:
            return FileResponse(STATIC_DIR / "dashboard.html")

    return app


app = create_app()
