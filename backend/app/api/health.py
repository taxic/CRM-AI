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
    return SystemStatus(status=overall, api=_liveness(settings), database=database, models=models)
