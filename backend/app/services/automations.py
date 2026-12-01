"""Scheduled automations: create, change, list, and queue a run.

Running an automation is the worker's job (app/worker/jobs.py). Here the
schedule is validated and `next_run_at` kept right: it is recomputed whenever
the schedule changes or the automation is switched back on, and cleared when
it is switched off. "Run now" sets it to now, so the worker picks it up at
its next tick.
"""

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import InvalidDataError, NotFoundError
from app.models import Automation
from app.models.enums import ActivityAction, Actor
from app.schemas.automation import (
    AutomationCreate,
    AutomationFilters,
    AutomationUpdate,
    check_schedule,
)
from app.services import activity
from app.services.base import column_values
from app.services.schedule import next_run

SCHEDULE_FIELDS = {"schedule", "time_of_day", "weekdays", "interval_minutes", "timezone", "enabled"}


def compute_next(a: Automation, after: datetime) -> datetime | None:
    if not a.enabled:
        return None
    return next_run(
        schedule=a.schedule,
        after=after,
        timezone=a.timezone,
        time_of_day=a.time_of_day,
        weekdays=a.weekdays,
        interval_minutes=a.interval_minutes,
    )


async def get(session: AsyncSession, ident: uuid.UUID) -> Automation:
    a = await session.get(Automation, ident)
    if a is None:
        raise NotFoundError(f"automation {ident} not found")
    return a


async def list_automations(
    session: AsyncSession, filters: AutomationFilters
) -> tuple[list[Automation], int]:
    clauses = []
    if filters.enabled is not None:
        clauses.append(Automation.enabled == filters.enabled)
    if filters.q:
        clauses.append(Automation.name.ilike(f"%{filters.q}%"))
    total = (await session.execute(select(func.count(Automation.id)).where(*clauses))).scalar_one()
    rows = await session.scalars(
        select(Automation)
        .where(*clauses)
        .order_by(Automation.name, Automation.id)
        .limit(filters.limit)
        .offset(filters.offset)
    )
    return list(rows), total


def _audit(session, actor: Actor, action: ActivityAction, a: Automation, changes: dict[str, Any]):
    activity.record(
        session,
        actor=actor,
        action=action,
        entity_type="automation",
        entity_id=a.id,
        summary=f"{action.value.capitalize()} automation '{a.name}'",
        changes=changes,
    )


async def create(
    session: AsyncSession, data: AutomationCreate, actor: Actor, now: datetime
) -> Automation:
    a = Automation(**data.model_dump())
    a.next_run_at = compute_next(a, now)
    session.add(a)
    await session.flush()
    _audit(session, actor, ActivityAction.created, a, column_values(a))
    return a


async def update(
    session: AsyncSession, ident: uuid.UUID, data: AutomationUpdate, actor: Actor, now: datetime
) -> Automation:
    a = await get(session, ident)
    before = column_values(a)
    values = data.model_dump(exclude_unset=True)
    for key, value in values.items():
        setattr(a, key, value)
    try:
        check_schedule(a.schedule, a.time_of_day, a.interval_minutes)
    except ValueError as exc:
        raise InvalidDataError(str(exc)) from exc
    if SCHEDULE_FIELDS & set(values):
        a.next_run_at = compute_next(a, now)
        a.retry_count = 0
    changes = {k: [before[k], v] for k, v in column_values(a).items() if before.get(k) != v}
    if not changes:
        return a
    await session.flush()
    _audit(session, actor, ActivityAction.updated, a, changes)
    return a


async def delete(session: AsyncSession, ident: uuid.UUID, actor: Actor) -> None:
    a = await get(session, ident)
    _audit(session, actor, ActivityAction.deleted, a, column_values(a))
    await session.delete(a)
    await session.flush()


async def queue_run(session: AsyncSession, ident: uuid.UUID, now: datetime) -> Automation:
    """Run as soon as the worker next looks, even if switched off."""
    a = await get(session, ident)
    a.next_run_at = now
    a.retry_count = 0
    await session.flush()
    return a
