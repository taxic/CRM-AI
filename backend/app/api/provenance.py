"""Endpoints for sources, entity links and the activity log.

    POST   /api/sources          record a source (idempotent on kind + external_id)
    GET    /api/sources          list sources
    GET    /api/sources/{id}     a source and the records derived from it
    POST   /api/links            link two entities
    GET    /api/links            list links, optionally for one entity (either end)
    GET    /api/links/{id}
    DELETE /api/links/{id}
    GET    /api/activity         the audit log, newest first

Sources and activity entries are append-only: there is no update or delete.
"""

import uuid
from typing import Annotated

from fastapi import APIRouter, Query, Response, status

from app.api.entities import API_ACTOR, SessionDep
from app.schemas.common import Page
from app.schemas.provenance import (
    SUGGESTED_RELATIONS,
    ActivityFilters,
    ActivityRead,
    LinkCreate,
    LinkFilters,
    LinkRead,
    SourceCreate,
    SourceDetail,
    SourceFilters,
    SourceRead,
)
from app.services import activity, provenance

router = APIRouter(prefix="/api")


@router.post("/sources", response_model=SourceRead, status_code=201, tags=["sources"])
async def create_source(session: SessionDep, body: SourceCreate, response: Response):
    source, created = await provenance.create_source(session, body, API_ACTOR)
    await session.commit()
    if not created:
        response.status_code = status.HTTP_200_OK
    return source


@router.get("/sources", response_model=Page[SourceRead], tags=["sources"])
async def list_sources(session: SessionDep, filters: Annotated[SourceFilters, Query()]):
    items, total = await provenance.list_sources(session, filters)
    return Page[SourceRead](
        items=[SourceRead.model_validate(i) for i in items],
        total=total,
        limit=filters.limit,
        offset=filters.offset,
    )


@router.get("/sources/{source_id}", response_model=SourceDetail, tags=["sources"])
async def get_source(session: SessionDep, source_id: uuid.UUID):
    source = await provenance.get_source(session, source_id)
    detail = SourceDetail.model_validate(source)
    detail.records = await provenance.records_from_source(session, source_id)
    return detail


@router.get("/links/relations", tags=["links"], summary="Suggested link relations")
async def link_relations() -> dict[str, str]:
    return SUGGESTED_RELATIONS


@router.post("/links", response_model=LinkRead, status_code=201, tags=["links"])
async def create_link(session: SessionDep, body: LinkCreate):
    link = await provenance.create_link(session, body, API_ACTOR)
    await session.commit()
    return link


@router.get("/links", response_model=Page[LinkRead], tags=["links"])
async def list_links(session: SessionDep, filters: Annotated[LinkFilters, Query()]):
    items, total = await provenance.list_links(session, filters)
    return Page[LinkRead](
        items=[LinkRead.model_validate(i) for i in items],
        total=total,
        limit=filters.limit,
        offset=filters.offset,
    )


@router.get("/links/{link_id}", response_model=LinkRead, tags=["links"])
async def get_link(session: SessionDep, link_id: uuid.UUID):
    return await provenance.get_link(session, link_id)


@router.delete("/links/{link_id}", status_code=204, tags=["links"])
async def delete_link(session: SessionDep, link_id: uuid.UUID) -> Response:
    await provenance.delete_link(session, link_id, API_ACTOR)
    await session.commit()
    return Response(status_code=204)


@router.get("/activity", response_model=Page[ActivityRead], tags=["activity"])
async def list_activity(session: SessionDep, filters: Annotated[ActivityFilters, Query()]):
    items, total = await activity.list_activity(session, filters)
    return Page[ActivityRead](
        items=[ActivityRead.model_validate(i) for i in items],
        total=total,
        limit=filters.limit,
        offset=filters.offset,
    )
