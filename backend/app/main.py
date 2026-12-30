"""FastAPI application factory."""

import logging
import time
import uuid
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware

from app import __version__
from app.api import (
    assistant,
    automation,
    calendar,
    entities,
    fitness,
    health,
    integrations,
    intelligence,
    provenance,
    search,
)
from app.core.config import Settings, get_settings
from app.core.errors import register_error_handlers
from app.core.logging import configure_logging, request_id_var
from app.db.session import Database
from app.llm.base import ModelProvider
from app.llm.capabilities import CapabilityCache
from app.llm.service import build_provider
from app.worker.service import Worker

logger = logging.getLogger("app")


def create_app(
    settings: Settings | None = None,
    *,
    db: Database | None = None,
    model_provider: ModelProvider | None = None,
) -> FastAPI:
    settings = settings or get_settings()
    configure_logging(settings.log_level, settings.log_format)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        app.state.settings = settings
        app.state.db = db or Database(settings)
        app.state.model_provider = model_provider or build_provider(settings)
        app.state.capabilities = CapabilityCache()
        logger.info(
            "Starting %s v%s (env=%s, provider=%s at %s, cloud_models_enabled=%s)",
            settings.app_name,
            __version__,
            settings.environment,
            settings.model_provider,
            settings.ollama_base_url,
            settings.cloud_models_enabled,
        )
        # Startup never blocks on dependencies and never downloads models:
        # if Postgres or Ollama is down, the API still starts and reports it.
        worker = None
        if settings.worker_in_api:
            worker = Worker(
                settings, app.state.db, app.state.model_provider, app.state.capabilities
            )
            worker.start()
        yield
        if worker is not None:
            await worker.stop()
        await app.state.model_provider.aclose()
        await app.state.db.dispose()
        logger.info("Shutdown complete")

    app = FastAPI(
        title=settings.app_name,
        version=__version__,
        description="API for the self-hosted personal operations system.",
        lifespan=lifespan,
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origin_list,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @app.middleware("http")
    async def request_context(request: Request, call_next):
        rid = request.headers.get("x-request-id") or uuid.uuid4().hex[:12]
        token = request_id_var.set(rid)
        started = time.perf_counter()
        try:
            response = await call_next(request)
            response.headers["x-request-id"] = rid
            logger.debug(
                "%s %s -> %s (%.1f ms)",
                request.method,
                request.url.path,
                response.status_code,
                (time.perf_counter() - started) * 1000,
            )
            return response
        finally:
            request_id_var.reset(token)

    register_error_handlers(app)
    app.include_router(health.router)
    for router in entities.routers:
        app.include_router(router)
    app.include_router(provenance.router)
    app.include_router(calendar.router)
    app.include_router(assistant.router)
    app.include_router(search.router)
    for router in automation.routers:
        app.include_router(router)
    app.include_router(integrations.router)
    app.include_router(intelligence.router)
    app.include_router(fitness.router)
    return app


app = create_app()
