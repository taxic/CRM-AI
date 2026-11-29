"""Services for sources (provenance) and entity links."""

import uuid

from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import ConflictError, InvalidDataError, NotFoundError
from app.models import ENTITY_MODELS, EntityLink, Source
from app.models.enums import ActivityAction, Actor
from app.schemas.provenance import (
    DerivedRecord,
    LinkCreate,
    LinkFilters,
    SourceCreate,
    SourceFilters,
)
from app.services import activity
from app.services.base import ensure_exists
from app.services.entities import SERVICES

# --- Sources --------------------------------------------------------------


async def create_source(
    session: AsyncSession, data: SourceCreate, actor: Actor
) -> tuple[Source, bool]:
    """Create a source, or return the existing one for the same kind + external_id.

    Returns (source, created).
    """
    if data.external_id is not None:
        existing = await session.scalar(
            select(Source).where(Source.kind == data.kind, Source.external_id == data.external_id)
        )
        if existing is not None:
            return existing, False
    values = data.model_dump(exclude={"metadata"}, exclude_none=True)
    source = Source(**values, meta=data.metadata, origin=actor)
    session.add(source)
    await session.flush()
    label = source.title or source.external_id or source.id
    activity.record(
        session,
        actor=actor,
        action=ActivityAction.created,
        entity_type="source",
        entity_id=source.id,
        summary=f"Recorded {source.kind.value} source '{label}'",
        changes={"kind": source.kind, "external_id": source.external_id, "uri": source.uri},
    )
    return source, True


async def get_source(session: AsyncSession, ident: uuid.UUID) -> Source:
    source = await session.get(Source, ident)
    if source is None:
        raise NotFoundError(f"source {ident} not found")
    return source


async def list_sources(session: AsyncSession, filters: SourceFilters) -> tuple[list[Source], int]:
    clauses = [Source.kind == filters.kind] if filters.kind else []
    total = (await session.execute(select(func.count(Source.id)).where(*clauses))).scalar_one()
    rows = await session.scalars(
        select(Source)
        .where(*clauses)
        .order_by(Source.captured_at.desc(), Source.id)
        .limit(filters.limit)
        .offset(filters.offset)
    )
    return list(rows), total


async def records_from_source(session: AsyncSession, ident: uuid.UUID) -> list[DerivedRecord]:
    """Every core record whose provenance is this source."""
    records: list[DerivedRecord] = []
    for entity_type, model in ENTITY_MODELS.items():
        rows = await session.scalars(select(model).where(model.source_id == ident).limit(200))
        service = SERVICES[entity_type]
        records.extend(
            DerivedRecord(entity_type=entity_type, id=row.id, label=service.label(row))
            for row in rows
        )
    return records


# --- Links ----------------------------------------------------------------


async def create_link(session: AsyncSession, data: LinkCreate, actor: Actor) -> EntityLink:
    if data.from_type == data.to_type and data.from_id == data.to_id:
        raise InvalidDataError("An entity cannot be linked to itself")
    await ensure_exists(session, ENTITY_MODELS[data.from_type], data.from_id, "from_id")
    await ensure_exists(session, ENTITY_MODELS[data.to_type], data.to_id, "to_id")
    if data.source_id is not None:
        await ensure_exists(session, Source, data.source_id, "source_id")
    duplicate = await session.scalar(
        select(EntityLink.id).where(
            EntityLink.from_type == data.from_type,
            EntityLink.from_id == data.from_id,
            EntityLink.to_type == data.to_type,
            EntityLink.to_id == data.to_id,
            EntityLink.relation == data.relation,
        )
    )
    if duplicate is not None:
        raise ConflictError(f"This link already exists (id {duplicate})")
    link = EntityLink(**data.model_dump(), origin=actor)
    session.add(link)
    await session.flush()
    activity.record(
        session,
        actor=actor,
        action=ActivityAction.created,
        entity_type="link",
        entity_id=link.id,
        summary=f"Linked {data.from_type.value} {data.relation} {data.to_type.value}",
        changes=data.model_dump(),
    )
    return link


async def get_link(session: AsyncSession, ident: uuid.UUID) -> EntityLink:
    link = await session.get(EntityLink, ident)
    if link is None:
        raise NotFoundError(f"link {ident} not found")
    return link


async def list_links(session: AsyncSession, filters: LinkFilters) -> tuple[list[EntityLink], int]:
    clauses = []
    if (filters.entity_type is None) != (filters.entity_id is None):
        raise InvalidDataError("entity_type and entity_id must be given together")
    if filters.entity_type is not None:
        clauses.append(
            or_(
                (EntityLink.from_type == filters.entity_type)
                & (EntityLink.from_id == filters.entity_id),
                (EntityLink.to_type == filters.entity_type)
                & (EntityLink.to_id == filters.entity_id),
            )
        )
    if filters.relation:
        clauses.append(EntityLink.relation == filters.relation)
    total = (await session.execute(select(func.count(EntityLink.id)).where(*clauses))).scalar_one()
    rows = await session.scalars(
        select(EntityLink)
        .where(*clauses)
        .order_by(EntityLink.created_at.desc(), EntityLink.id)
        .limit(filters.limit)
        .offset(filters.offset)
    )
    return list(rows), total


async def delete_link(session: AsyncSession, ident: uuid.UUID, actor: Actor) -> None:
    link = await get_link(session, ident)
    summary = f"Unlinked {link.from_type.value} {link.relation} {link.to_type.value}"
    changes = {
        "from_type": link.from_type,
        "from_id": link.from_id,
        "to_type": link.to_type,
        "to_id": link.to_id,
        "relation": link.relation,
    }
    await session.delete(link)
    await session.flush()
    activity.record(
        session,
        actor=actor,
        action=ActivityAction.deleted,
        entity_type="link",
        entity_id=ident,
        summary=summary,
        changes=changes,
    )
