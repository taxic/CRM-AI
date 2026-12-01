"""Integration endpoints (Phase 7).

GET    /api/integrations/info                 what is configured in .env (Google, secret key)
GET    /api/integrations                      list connections
GET    /api/integrations/{id}                 one connection (with counts of imported items)
PATCH  /api/integrations/{id}                 rename, switch on/off, choose calendars,
                                              Gmail on/off, MCP settings and tool choices
DELETE /api/integrations/{id}?delete_imported=true                              -> 204
POST   /api/integrations/{id}/sync            sync now (the worker picks it up)
POST   /api/integrations/{id}/tools/refresh   MCP: list the server's tools again
GET    /api/integrations/{id}/runs            sync history

POST   /api/integrations/google/connect       start Google sign-in -> {auth_url}
POST   /api/integrations/google/callback      finish it: {code, state} or {url} (pasted)
POST   /api/integrations/mcp                  add an MCP server (connects and lists tools) -> 201

Credentials are write-only: they are encrypted on the way in and never returned.
"""

import uuid
from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, Query, Request, Response, status
from sqlalchemy import select

from app.api.entities import SessionDep
from app.core.errors import InvalidDataError
from app.models import JobRun
from app.models.enums import IntegrationKind
from app.schemas.automation import JobRunRead
from app.schemas.integrations import (
    GoogleCallback,
    GoogleConnect,
    GoogleConnectStarted,
    IntegrationRead,
    IntegrationsInfo,
    IntegrationUpdate,
    McpCreate,
    SyncQueued,
)
from app.services import integrations as service

router = APIRouter(prefix="/api/integrations", tags=["integrations"])


def now() -> datetime:
    return datetime.now(UTC)


def _settings(request: Request):
    return request.app.state.settings


@router.get("/info", response_model=IntegrationsInfo)
async def integrations_info(request: Request) -> IntegrationsInfo:
    return service.info(_settings(request))


@router.get("", response_model=list[IntegrationRead])
async def list_integrations(session: SessionDep, request: Request) -> list[IntegrationRead]:
    settings = _settings(request)
    return [
        await service.to_read(session, settings, i)
        for i in await service.list_integrations(session)
    ]


@router.post("/google/connect", response_model=GoogleConnectStarted)
async def google_connect(
    session: SessionDep, request: Request, body: GoogleConnect
) -> GoogleConnectStarted:
    integration, url = await service.google_start(session, _settings(request), body, now())
    await session.commit()
    return GoogleConnectStarted(integration_id=integration.id, auth_url=url)


@router.post("/google/callback", response_model=IntegrationRead)
async def google_callback(
    session: SessionDep, request: Request, body: GoogleCallback
) -> IntegrationRead:
    settings = _settings(request)
    integration = await service.google_finish(session, settings, body, now())
    await session.commit()
    return await service.to_read(session, settings, integration, counts=True)


@router.post("/mcp", response_model=IntegrationRead, status_code=status.HTTP_201_CREATED)
async def add_mcp_server(session: SessionDep, request: Request, body: McpCreate) -> IntegrationRead:
    settings = _settings(request)
    integration = await service.mcp_create(session, settings, body, now())
    await session.commit()
    return await service.to_read(session, settings, integration)


@router.get("/{integration_id}", response_model=IntegrationRead)
async def get_integration(
    session: SessionDep, request: Request, integration_id: uuid.UUID
) -> IntegrationRead:
    integration = await service.get(session, integration_id)
    return await service.to_read(session, _settings(request), integration, counts=True)


@router.patch("/{integration_id}", response_model=IntegrationRead)
async def update_integration(
    session: SessionDep, request: Request, integration_id: uuid.UUID, body: IntegrationUpdate
) -> IntegrationRead:
    settings = _settings(request)
    integration = await service.update(session, settings, integration_id, body, now())
    await session.commit()
    return await service.to_read(session, settings, integration, counts=True)


@router.delete("/{integration_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_integration(
    session: SessionDep,
    integration_id: uuid.UUID,
    delete_imported: Annotated[bool, Query()] = False,
) -> Response:
    await service.delete(session, integration_id, delete_imported=delete_imported)
    await session.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/{integration_id}/sync", response_model=SyncQueued)
async def sync_now(session: SessionDep, integration_id: uuid.UUID) -> SyncQueued:
    integration = await service.queue_sync(session, integration_id, now())
    await session.commit()
    return SyncQueued(id=integration.id, next_sync_at=integration.next_sync_at)


@router.post("/{integration_id}/tools/refresh", response_model=IntegrationRead)
async def refresh_tools(
    session: SessionDep, request: Request, integration_id: uuid.UUID
) -> IntegrationRead:
    settings = _settings(request)
    integration = await service.get(session, integration_id, lock=True)
    if integration.kind != IntegrationKind.mcp:
        raise InvalidDataError("Only MCP servers have tools to refresh")
    await service.mcp_refresh(session, settings, integration, now())
    await session.commit()
    return await service.to_read(session, settings, integration)


@router.get("/{integration_id}/runs", response_model=list[JobRunRead])
async def sync_runs(
    session: SessionDep,
    integration_id: uuid.UUID,
    limit: Annotated[int, Query(ge=1, le=200)] = 20,
) -> list[JobRun]:
    await service.get(session, integration_id)
    rows = await session.scalars(
        select(JobRun)
        .where(JobRun.integration_id == integration_id)
        .order_by(JobRun.started_at.desc())
        .limit(limit)
    )
    return list(rows)
