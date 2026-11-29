"""The audit trail. Every write in the service layer records an Activity row
in the same transaction as the change itself, so the log cannot drift."""

import uuid
from datetime import date, datetime
from enum import Enum
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Activity
from app.models.enums import ActivityAction, Actor
from app.schemas.provenance import ActivityFilters


def jsonable(value: Any) -> Any:
    if isinstance(value, Enum):
        return value.value
    if isinstance(value, uuid.UUID):
        return str(value)
    if isinstance(value, datetime | date):
        return value.isoformat()
    if isinstance(value, dict):
        return {str(k): jsonable(v) for k, v in value.items()}
    if isinstance(value, list | tuple):
        return [jsonable(v) for v in value]
    return value


def record(
    session: AsyncSession,
    *,
    actor: Actor,
    action: ActivityAction,
    entity_type: str,
    entity_id: uuid.UUID,
    summary: str,
    changes: dict[str, Any] | None = None,
) -> Activity:
    entry = Activity(
        actor=actor,
        action=action,
        entity_type=entity_type,
        entity_id=entity_id,
        summary=summary[:500],
        changes=jsonable(changes or {}),
    )
    session.add(entry)
    return entry


async def list_activity(
    session: AsyncSession, filters: ActivityFilters
) -> tuple[list[Activity], int]:
    clauses = []
    if filters.entity_type:
        clauses.append(Activity.entity_type == filters.entity_type)
    if filters.entity_id:
        clauses.append(Activity.entity_id == filters.entity_id)
    if filters.actor:
        clauses.append(Activity.actor == filters.actor)
    total = (await session.execute(select(func.count(Activity.id)).where(*clauses))).scalar_one()
    rows = await session.scalars(
        select(Activity)
        .where(*clauses)
        .order_by(Activity.occurred_at.desc(), Activity.id)
        .limit(filters.limit)
        .offset(filters.offset)
    )
    return list(rows), total
