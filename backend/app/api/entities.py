"""CRUD endpoints for the core entities.

Every entity (including memories) gets the same five routes:

    GET    /api/<plural>          list, with filters and pagination
    POST   /api/<plural>          create            -> 201
    GET    /api/<plural>/{id}     read
    PATCH  /api/<plural>/{id}     partial update (only the fields sent)
    DELETE /api/<plural>/{id}     delete            -> 204

Handlers are thin: validation, business rules and auditing live in the
service layer. Requests through the API act as `Actor.user`.
"""

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Response, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_session
from app.models.enums import Actor
from app.schemas import entities as s
from app.schemas import memory as ms
from app.schemas.common import Page
from app.services import entities as svc
from app.services.base import EntityService

SessionDep = Annotated[AsyncSession, Depends(get_session)]
API_ACTOR = Actor.user  # until authentication exists, every API caller is the user


def crud_router(
    service: EntityService,
    *,
    path: str,
    tag: str,
    create_schema: type,
    update_schema: type,
    read_schema: type,
    filters_schema: type,
) -> APIRouter:
    router = APIRouter(prefix=f"/api/{path}", tags=[tag])
    name = service.entity_type.value

    @router.get("", response_model=Page[read_schema], summary=f"List {path}")
    async def list_items(session: SessionDep, filters: Annotated[filters_schema, Query()]):
        items, total = await service.list(session, filters)
        return Page[read_schema](
            items=[read_schema.model_validate(i) for i in items],
            total=total,
            limit=filters.limit,
            offset=filters.offset,
        )

    @router.post(
        "",
        response_model=read_schema,
        status_code=status.HTTP_201_CREATED,
        summary=f"Create {name}",
    )
    async def create_item(session: SessionDep, body: create_schema):
        obj = await service.create(session, body, API_ACTOR)
        await session.commit()
        return obj

    @router.get("/{item_id}", response_model=read_schema, summary=f"Get {name}")
    async def get_item(session: SessionDep, item_id: uuid.UUID):
        return await service.get(session, item_id)

    @router.patch("/{item_id}", response_model=read_schema, summary=f"Update {name}")
    async def update_item(session: SessionDep, item_id: uuid.UUID, body: update_schema):
        obj = await service.update(session, item_id, body, API_ACTOR)
        await session.commit()
        return obj

    @router.delete("/{item_id}", status_code=status.HTTP_204_NO_CONTENT, summary=f"Delete {name}")
    async def delete_item(session: SessionDep, item_id: uuid.UUID) -> Response:
        await service.delete(session, item_id, API_ACTOR)
        await session.commit()
        return Response(status_code=status.HTTP_204_NO_CONTENT)

    return router


routers = [
    crud_router(
        svc.people,
        path="people",
        tag="people",
        create_schema=s.PersonCreate,
        update_schema=s.PersonUpdate,
        read_schema=s.PersonRead,
        filters_schema=s.PersonFilters,
    ),
    crud_router(
        svc.projects,
        path="projects",
        tag="projects",
        create_schema=s.ProjectCreate,
        update_schema=s.ProjectUpdate,
        read_schema=s.ProjectRead,
        filters_schema=s.ProjectFilters,
    ),
    crud_router(
        svc.tasks,
        path="tasks",
        tag="tasks",
        create_schema=s.TaskCreate,
        update_schema=s.TaskUpdate,
        read_schema=s.TaskRead,
        filters_schema=s.TaskFilters,
    ),
    crud_router(
        svc.events,
        path="events",
        tag="events",
        create_schema=s.EventCreate,
        update_schema=s.EventUpdate,
        read_schema=s.EventRead,
        filters_schema=s.EventFilters,
    ),
    crud_router(
        svc.commitments,
        path="commitments",
        tag="commitments",
        create_schema=s.CommitmentCreate,
        update_schema=s.CommitmentUpdate,
        read_schema=s.CommitmentRead,
        filters_schema=s.CommitmentFilters,
    ),
    crud_router(
        svc.interactions,
        path="interactions",
        tag="interactions",
        create_schema=s.InteractionCreate,
        update_schema=s.InteractionUpdate,
        read_schema=s.InteractionRead,
        filters_schema=s.InteractionFilters,
    ),
    crud_router(
        svc.memories,
        path="memories",
        tag="memory",
        create_schema=ms.MemoryCreate,
        update_schema=ms.MemoryUpdate,
        read_schema=ms.MemoryRead,
        filters_schema=ms.MemoryFilters,
    ),
]
