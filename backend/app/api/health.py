"""Health and status endpoints.

- GET /api/health          liveness: the API process is up (no dependencies)
- GET /api/health/db       PostgreSQL connectivity
- GET /api/health/ollama   Ollama reachability + configured models
- GET /api/status          everything above in one call (used by the dashboard)

Dependency checks return HTTP 200 with a status field, except /api/health/db
and /api/health/ollama which return 503 when the dependency is unreachable,
so they can be used directly by monitors.
"""

from datetime import UTC, datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Response
from pydantic import BaseModel

from app import __version__
from app.api.deps import get_app_settings, get_db, get_provider
from app.core.config import Settings
from app.db.session import Database
from app.llm.base import ModelProvider
from app.llm.service import ModelRuntimeStatus, get_runtime_status
from app.schemas.automation import WorkerStatus

router = APIRouter(prefix="/api", tags=["health"])


class Liveness(BaseModel):
    status: Literal["ok"] = "ok"
    service: str
    version: str
    environment: str
    time: datetime


class DatabaseStatus(BaseModel):
    status: Literal["ok", "unavailable"]
    server_version: str | None = None
    migration_revision: str | None = None
    latency_ms: float | None = None
    error: str | None = None


class SystemStatus(BaseModel):
    status: Literal["ok", "degraded", "unavailable"]
    api: Liveness
    database: DatabaseStatus
    models: ModelRuntimeStatus
    # Background worker (reminders, automations). Shown, but not part of the
    # overall status: the API and the assistant work without it.
    worker: WorkerStatus | None = None


SettingsDep = Annotated[Settings, Depends(get_app_settings)]
DbDep = Annotated[Database, Depends(get_db)]
ProviderDep = Annotated[ModelProvider, Depends(get_provider)]


def _liveness(settings: Settings) -> Liveness:
    return Liveness(
        service=settings.app_name,
        version=__version__,
        environment=settings.environment,
        time=datetime.now(UTC),
    )


@router.get("/health", response_model=Liveness)
async def health(settings: SettingsDep) -> Liveness:
    return _liveness(settings)


@router.get("/health/db", response_model=DatabaseStatus)
async def health_db(db: DbDep, response: Response) -> DatabaseStatus:
    result = DatabaseStatus(**await db.check())
    if result.status != "ok":
        response.status_code = 503
    return result


@router.get("/health/ollama", response_model=ModelRuntimeStatus)
async def health_ollama(
    provider: ProviderDep, settings: SettingsDep, response: Response
) -> ModelRuntimeStatus:
    result = await get_runtime_status(provider, settings)
    if result.status == "unavailable":
        response.status_code = 503
    return result


@router.get("/status", response_model=SystemStatus)
async def system_status(db: DbDep, provider: ProviderDep, settings: SettingsDep) -> SystemStatus:
    database = DatabaseStatus(**await db.check())
    models = await get_runtime_status(provider, settings)
    if database.status != "ok":
        overall = "unavailable"
    elif models.status != "ok":
        overall = "degraded"
    else:
        overall = "ok"
    return SystemStatus(
        status=overall,
        api=_liveness(settings),
        database=database,
        models=models,
        worker=await _worker(db, settings, database.status == "ok"),
    )


async def _worker(db: Database, settings: Settings, db_ok: bool) -> WorkerStatus:
    from app.api.automation import worker_status

    unknown = WorkerStatus(
        status="unknown",
        in_api=settings.worker_in_api,
        tick_seconds=settings.worker_tick_seconds,
        detail="Cannot read the worker status while the database is unavailable.",
    )
    if not db_ok:
        return unknown
    try:
        async with db.sessionmaker() as session:
            return await worker_status(session, settings, datetime.now(UTC))
    except Exception:  # noqa: BLE001 - status checks never raise (e.g. not migrated yet)
        return unknown
