"""Read-only calendar view: what happens, and what is due, in a time range.

Tasks and events stay separate: events are expanded into occurrences (one per
repeat), tasks are listed by due time. Nothing here writes; changes go through
the task and event services.
"""

from datetime import datetime

from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Event, Task
from app.models.enums import EventStatus, TaskStatus
from app.schemas.calendar import CalendarQuery, CalendarRange, EventOccurrence
from app.schemas.entities import TaskRead
from app.services.recurrence import occurrences

MAX_OCCURRENCES = 2000
MAX_TASKS = 500


async def calendar_range(session: AsyncSession, query: CalendarQuery) -> CalendarRange:
    start, end = query.start, query.end
    found, truncated = await _occurrences(session, start, end, query.include_cancelled)
    tasks: list[TaskRead] = []
    if query.include_tasks:
        rows = list(
            await session.scalars(
                select(Task)
                .where(
                    Task.due_at >= start,
                    Task.due_at < end,
                    Task.status != TaskStatus.cancelled,
                )
                .order_by(Task.due_at, Task.id)
                .limit(MAX_TASKS + 1)
            )
        )
        if len(rows) > MAX_TASKS:
            rows, truncated = rows[:MAX_TASKS], True
        tasks = [TaskRead.model_validate(t) for t in rows]
    return CalendarRange(start=start, end=end, occurrences=found, tasks=tasks, truncated=truncated)


async def _occurrences(
    session: AsyncSession, start: datetime, end: datetime, include_cancelled: bool
) -> tuple[list[EventOccurrence], bool]:
    clauses = [
        Event.starts_at < end,
        or_(
            Event.recurrence_rule.is_not(None),
            # A superset; recurrence.overlaps applies the exact rule.
            func.coalesce(Event.ends_at, Event.starts_at) >= start,
        ),
    ]
    if not include_cancelled:
        clauses.append(Event.status != EventStatus.cancelled)
    events = await session.scalars(select(Event).where(*clauses).order_by(Event.starts_at))

    found: list[EventOccurrence] = []
    truncated = False
    for event in events:
        # One extra per event tells us whether the cap was reached.
        remaining = MAX_OCCURRENCES + 1 - len(found)
        for occ in occurrences(
            starts_at=event.starts_at,
            ends_at=event.ends_at,
            timezone=event.timezone,
            rule=event.recurrence_rule,
            window_start=start,
            window_end=end,
            limit=remaining,
        ):
            found.append(
                EventOccurrence(
                    event_id=event.id,
                    title=event.title,
                    location=event.location,
                    starts_at=occ.starts_at,
                    ends_at=occ.ends_at,
                    all_day=event.all_day,
                    timezone=event.timezone,
                    status=event.status,
                    recurring=event.recurrence_rule is not None,
                    project_id=event.project_id,
                )
            )
    found.sort(key=lambda o: (o.starts_at, str(o.event_id)))
    if len(found) > MAX_OCCURRENCES:
        # Keep the earliest ones, so the visible part of the range is complete.
        found, truncated = found[:MAX_OCCURRENCES], True
    return found, truncated
