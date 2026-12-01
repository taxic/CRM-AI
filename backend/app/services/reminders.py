"""Reminders: planning automatic ones, firing due ones, and managing custom ones.

Automatic reminders
    The worker plans one reminder per open task with a due time and per event
    occurrence (repeating events included) starting within the next
    REMINDER_LOOKAHEAD_HOURS. Changing a due time or start moves the
    reminder; completing or deleting the record drops it. Cancelling an
    automatic reminder is remembered, so it is not planned again.

Firing
    Due reminders become inbox notifications. An automatic reminder is
    checked once more just before it fires, and quietly cancelled if its task
    was completed or its event moved in the meantime, or if it is so late
    (the worker was down) that the moment has passed.

Custom reminders are created by the user or the assistant, optionally about a
task, event or commitment, and are audited like other changes.
"""

import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import and_, delete, func, or_, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.errors import InvalidDataError, NotFoundError
from app.models import Commitment, Event, Reminder, Task
from app.models.enums import (
    ActivityAction,
    Actor,
    EntityType,
    EventStatus,
    NotificationKind,
    ReminderSource,
    ReminderStatus,
    TaskStatus,
)
from app.schemas.automation import ReminderCreate, ReminderFilters, ReminderUpdate
from app.services import activity
from app.services.notifications import notify
from app.services.recurrence import get_zone, occurrences
from app.services.schedule import local_instant, parse_time_of_day

OPEN_TASK = [TaskStatus.todo, TaskStatus.in_progress, TaskStatus.waiting]
# A reminder this late after the moment it announces is dropped, not sent.
GRACE = timedelta(minutes=10)
FIRE_BATCH = 200
REMINDABLE: dict[EntityType, type] = {
    EntityType.task: Task,
    EntityType.event: Event,
    EntityType.commitment: Commitment,
}


@dataclass(frozen=True)
class Planned:
    entity_type: EntityType
    entity_id: uuid.UUID
    occurrence_at: datetime
    remind_at: datetime
    title: str


@dataclass
class TickResult:
    planned: int = 0
    moved: int = 0
    dropped: int = 0
    sent: int = 0
    skipped: int = 0

    def summary(self) -> str | None:
        parts = [
            f"{n} {label}"
            for n, label in (
                (self.sent, "sent"),
                (self.planned, "planned"),
                (self.moved, "moved"),
                (self.dropped, "dropped"),
                (self.skipped, "skipped"),
            )
            if n
        ]
        return "Reminders: " + ", ".join(parts) if parts else None


# --- timing -----------------------------------------------------------------


def _is_date_only(due: datetime, zone_name: str) -> bool:
    """Tasks due "on a date" are stored at 23:59 local (the UI convention)."""
    local = due.astimezone(get_zone(zone_name))
    return local.hour == 23 and local.minute == 59


def task_remind_at(due: datetime, settings: Settings) -> datetime:
    tz = settings.default_timezone
    if _is_date_only(due, tz):
        day = due.astimezone(get_zone(tz)).date()
        return local_instant(day, parse_time_of_day(settings.reminder_all_day_time), tz)
    return due - timedelta(minutes=settings.reminder_task_minutes_before)


def event_remind_at(start: datetime, all_day: bool, timezone: str, settings: Settings) -> datetime:
    if all_day:
        day = start.astimezone(get_zone(timezone)).date()
        return local_instant(day, parse_time_of_day(settings.reminder_all_day_time), timezone)
    return start - timedelta(minutes=settings.reminder_event_minutes_before)


def describe_when(moment: datetime, now: datetime, zone_name: str, *, all_day: bool = False) -> str:
    """'today at 17:00', 'tomorrow at 09:00', 'Mon 7 Dec at 09:00' (or without the time)."""
    zone = get_zone(zone_name)
    local = moment.astimezone(zone)
    today = now.astimezone(zone).date()
    days = (local.date() - today).days
    if days == 0:
        day = "today"
    elif days == 1:
        day = "tomorrow"
    elif days == -1:
        day = "yesterday"
    else:
        day = f"{local:%a} {local.day} {local:%b}"
    return day if all_day else f"{day} at {local:%H:%M}"


# --- planning ---------------------------------------------------------------


async def desired(session: AsyncSession, settings: Settings, now: datetime) -> list[Planned]:
    """Automatic reminders that should exist for the planning window."""
    start, end = now - GRACE, now + timedelta(hours=settings.reminder_lookahead_hours)
    out: list[Planned] = []
    tasks = await session.scalars(
        select(Task).where(Task.status.in_(OPEN_TASK), Task.due_at >= start, Task.due_at < end)
    )
    for task in tasks:
        out.append(
            Planned(
                EntityType.task,
                task.id,
                task.due_at,
                task_remind_at(task.due_at, settings),
                task.title,
            )
        )
    events = await session.scalars(
        select(Event).where(
            Event.status != EventStatus.cancelled,
            Event.starts_at < end,
            or_(Event.recurrence_rule.is_not(None), Event.starts_at >= start),
        )
    )
    for event in events:
        for occ in occurrences(
            starts_at=event.starts_at,
            ends_at=None,  # remind about starts only
            timezone=event.timezone,
            rule=event.recurrence_rule,
            window_start=start,
            window_end=end,
            limit=200,
        ):
            out.append(
                Planned(
                    EntityType.event,
                    event.id,
                    occ.starts_at,
                    event_remind_at(occ.starts_at, event.all_day, event.timezone, settings),
                    event.title,
                )
            )
    return out


async def plan(session: AsyncSession, settings: Settings, now: datetime, result: TickResult):
    """Bring automatic reminders in line with tasks and events."""
    if not settings.reminders_auto:
        return
    wanted = {
        (p.entity_type, p.entity_id, p.occurrence_at): p
        for p in await desired(session, settings, now)
    }
    existing = list(
        await session.scalars(
            select(Reminder).where(
                Reminder.source == ReminderSource.auto,
                or_(
                    Reminder.status == ReminderStatus.scheduled,
                    Reminder.occurrence_at >= now - GRACE,
                ),
            )
        )
    )
    have = {(r.entity_type, r.entity_id, r.occurrence_at): r for r in existing}

    for key, p in wanted.items():
        row = have.get(key)
        if row is None:
            stmt = (
                insert(Reminder)
                .values(
                    id=uuid.uuid4(),
                    title=p.title[:500],
                    remind_at=p.remind_at,
                    entity_type=p.entity_type.value,
                    entity_id=p.entity_id,
                    source=ReminderSource.auto.value,
                    occurrence_at=p.occurrence_at,
                    status=ReminderStatus.scheduled.value,
                    origin=Actor.system.value,
                )
                .on_conflict_do_nothing(
                    index_elements=["entity_type", "entity_id", "occurrence_at"],
                    index_where=Reminder.source == ReminderSource.auto.value,
                )
            )
            if (await session.execute(stmt)).rowcount:
                result.planned += 1
        elif row.status == ReminderStatus.scheduled and (
            row.remind_at != p.remind_at or row.title != p.title[:500]
        ):
            # Offsets or the title changed.
            row.remind_at = p.remind_at
            row.title = p.title[:500]
            result.moved += 1

    # Scheduled automatic reminders that no longer match anything inside the
    # window: the task was completed, rescheduled or deleted, the event moved.
    window_start = now - GRACE
    window_end = now + timedelta(hours=settings.reminder_lookahead_hours)
    stale = [
        r.id
        for key, r in have.items()
        if r.status == ReminderStatus.scheduled
        and key not in wanted
        and r.occurrence_at is not None
        and window_start <= r.occurrence_at < window_end
    ]
    if stale:
        await session.execute(delete(Reminder).where(Reminder.id.in_(stale)))
        result.dropped += len(stale)
    await session.flush()


# --- firing -----------------------------------------------------------------


async def _still_valid(session: AsyncSession, r: Reminder, now: datetime) -> bool:
    """Whether an automatic reminder still announces something real."""
    if r.occurrence_at is None or r.entity_id is None:
        return True
    if r.occurrence_at < now - GRACE:
        return False  # too late to be useful
    if r.entity_type == EntityType.task:
        task = await session.get(Task, r.entity_id)
        return task is not None and task.status in OPEN_TASK and task.due_at == r.occurrence_at
    if r.entity_type == EntityType.event:
        event = await session.get(Event, r.entity_id)
        if event is None or event.status == EventStatus.cancelled:
            return False
        return any(
            occ.starts_at == r.occurrence_at
            for occ in occurrences(
                starts_at=event.starts_at,
                ends_at=None,
                timezone=event.timezone,
                rule=event.recurrence_rule,
                window_start=r.occurrence_at,
                window_end=r.occurrence_at + timedelta(seconds=1),
                limit=1,
            )
        )
    return True


async def _message(session: AsyncSession, r: Reminder, settings: Settings, now: datetime):
    """(title, body) of the notification for a reminder."""
    tz = settings.default_timezone
    body_parts: list[str] = []
    if r.entity_type == EntityType.task and r.entity_id:
        task = await session.get(Task, r.entity_id)
        if task is not None and task.due_at is not None:
            date_only = _is_date_only(task.due_at, tz)
            body_parts.append(f"Due {describe_when(task.due_at, now, tz, all_day=date_only)}.")
    elif r.entity_type == EntityType.event and r.entity_id:
        event = await session.get(Event, r.entity_id)
        if event is not None:
            start = r.occurrence_at or event.starts_at
            zone = event.timezone if event.all_day else tz
            body_parts.append(
                f"Starts {describe_when(start, now, zone, all_day=event.all_day)}"
                + (f" at {event.location}." if event.location else ".")
            )
    elif r.entity_type == EntityType.commitment and r.entity_id:
        commitment = await session.get(Commitment, r.entity_id)
        if commitment is not None and commitment.due_at is not None:
            body_parts.append(f"Due {describe_when(commitment.due_at, now, tz)}.")
    if r.note:
        body_parts.append(r.note)
    return r.title, " ".join(body_parts) or None


async def fire_due(session: AsyncSession, settings: Settings, now: datetime, result: TickResult):
    due = list(
        await session.scalars(
            select(Reminder)
            .where(Reminder.status == ReminderStatus.scheduled, Reminder.remind_at <= now)
            .order_by(Reminder.remind_at, Reminder.id)
            .limit(FIRE_BATCH)
            .with_for_update(skip_locked=True)
        )
    )
    for r in due:
        if r.source == ReminderSource.auto and not await _still_valid(session, r, now):
            r.status = ReminderStatus.cancelled
            result.skipped += 1
            continue
        title, body = await _message(session, r, settings, now)
        notify(
            session,
            kind=NotificationKind.reminder,
            title=title,
            body=body,
            entity_type=r.entity_type,
            entity_id=r.entity_id,
            reminder_id=r.id,
        )
        r.status = ReminderStatus.sent
        r.sent_at = now
        result.sent += 1
    await session.flush()


async def tick(session: AsyncSession, settings: Settings, now: datetime) -> TickResult:
    result = TickResult()
    await plan(session, settings, now, result)
    await fire_due(session, settings, now, result)
    return result


# --- custom reminders (API and assistant) -------------------------------------


def _audit(session, actor: Actor, action: ActivityAction, r: Reminder, changes: dict[str, Any]):
    activity.record(
        session,
        actor=actor,
        action=action,
        entity_type="reminder",
        entity_id=r.id,
        summary=f"{action.value.capitalize()} reminder '{r.title}'",
        changes=changes,
    )


async def _entity_title(session: AsyncSession, entity_type: EntityType, ident: uuid.UUID) -> str:
    model = REMINDABLE.get(entity_type)
    if model is None:
        raise InvalidDataError(f"entity_type: reminders cannot be about a {entity_type.value}")
    obj = await session.get(model, ident)
    if obj is None:
        raise InvalidDataError(f"entity_id: no {entity_type.value} with id {ident}")
    return obj.title


async def create(session: AsyncSession, data: ReminderCreate, actor: Actor) -> Reminder:
    entity_type = EntityType(data.entity_type) if data.entity_type else None
    title = data.title
    if entity_type is not None and data.entity_id is not None:
        entity_title = await _entity_title(session, entity_type, data.entity_id)
        title = title or entity_title
    r = Reminder(
        title=title,
        note=data.note,
        remind_at=data.remind_at,
        entity_type=entity_type,
        entity_id=data.entity_id,
        source=ReminderSource.custom,
        status=ReminderStatus.scheduled,
        origin=actor,
    )
    session.add(r)
    await session.flush()
    _audit(
        session,
        actor,
        ActivityAction.created,
        r,
        {
            "title": r.title,
            "remind_at": r.remind_at,
            "entity_type": entity_type,
            "entity_id": r.entity_id,
            "note": r.note,
        },
    )
    return r


async def get(session: AsyncSession, ident: uuid.UUID) -> Reminder:
    r = await session.get(Reminder, ident)
    if r is None:
        raise NotFoundError(f"reminder {ident} not found")
    return r


async def update(
    session: AsyncSession, ident: uuid.UUID, data: ReminderUpdate, actor: Actor
) -> Reminder:
    r = await get(session, ident)
    values = data.model_dump(exclude_unset=True)
    for key in ("remind_at", "title", "status"):
        if key in values and values[key] is None:
            raise InvalidDataError(f"'{key}' cannot be null")
    if r.source == ReminderSource.auto and set(values) - {"status"}:
        raise InvalidDataError(
            "Automatic reminders follow their task or event; change the due time or start "
            "instead, or cancel this reminder and add your own."
        )
    if r.status == ReminderStatus.sent and set(values) - {"note", "title"}:
        raise InvalidDataError("This reminder was already sent; add a new one instead")
    changes: dict[str, list[Any]] = {}
    for key, value in values.items():
        if key == "status":
            value = ReminderStatus(value)
        old = getattr(r, key)
        if old != value:
            changes[key] = [old, value]
            setattr(r, key, value)
    if not changes:
        return r
    await session.flush()
    _audit(session, actor, ActivityAction.updated, r, changes)
    return r


async def delete_reminder(session: AsyncSession, ident: uuid.UUID, actor: Actor) -> None:
    r = await get(session, ident)
    if r.source == ReminderSource.auto:
        raise InvalidDataError(
            "Automatic reminders cannot be deleted (they would be planned again); cancel it instead"
        )
    _audit(session, actor, ActivityAction.deleted, r, {"title": r.title, "remind_at": r.remind_at})
    await session.delete(r)
    await session.flush()


async def list_reminders(
    session: AsyncSession, filters: ReminderFilters
) -> tuple[list[Reminder], int]:
    clauses = []
    if filters.status:
        clauses.append(Reminder.status == filters.status)
    if filters.source:
        clauses.append(Reminder.source == filters.source)
    if filters.entity_type:
        clauses.append(Reminder.entity_type == filters.entity_type)
    if filters.entity_id:
        clauses.append(Reminder.entity_id == filters.entity_id)
    if filters.after:
        clauses.append(Reminder.remind_at >= filters.after)
    if filters.before:
        clauses.append(Reminder.remind_at < filters.before)
    if filters.q:
        clauses.append(Reminder.title.ilike(f"%{filters.q}%"))
    total = (await session.execute(select(func.count(Reminder.id)).where(*clauses))).scalar_one()
    rows = await session.scalars(
        select(Reminder)
        .where(and_(*clauses))
        .order_by(Reminder.remind_at, Reminder.id)
        .limit(filters.limit)
        .offset(filters.offset)
    )
    return list(rows), total
