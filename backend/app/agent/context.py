"""Context retrieval: a compact snapshot of what matters right now.

Sent with every request so the assistant can answer common questions ("what
is overdue?", "what's on this week?") without any tool calls. This matters
most for models that cannot call tools at all. Anything beyond the snapshot
is fetched with the read tools.
"""

from dataclasses import dataclass
from datetime import datetime, time, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agent.tools import OPEN_STATUSES, local
from app.models import Commitment, Task
from app.models.enums import CommitmentStatus, Priority
from app.schemas.calendar import CalendarQuery
from app.services import calendar as calendar_service

SECTION_LIMIT = 10
UPCOMING_DAYS = 7


@dataclass
class ContextSnapshot:
    text: str
    open_tasks: int
    overdue_tasks: int


def _task_line(t: Task, tz: ZoneInfo) -> str:
    due = f", due {local(t.due_at, tz)}" if t.due_at else ""
    return f"- [{t.id}] {t.title} ({t.status.value}, {t.priority.value}{due})"


async def build_snapshot(session: AsyncSession, now: datetime, tz: ZoneInfo) -> ContextSnapshot:
    today = now.astimezone(tz).date()
    week_end = datetime.combine(today + timedelta(days=UPCOMING_DAYS + 1), time(0), tzinfo=tz)
    open_clause = Task.status.in_(OPEN_STATUSES)

    open_count = (
        await session.execute(select(func.count(Task.id)).where(open_clause))
    ).scalar_one()
    overdue = list(
        await session.scalars(
            select(Task)
            .where(open_clause, Task.due_at < now)
            .order_by(Task.due_at)
            .limit(SECTION_LIMIT + 1)
        )
    )
    overdue_count = (
        await session.execute(select(func.count(Task.id)).where(open_clause, Task.due_at < now))
    ).scalar_one()
    upcoming = list(
        await session.scalars(
            select(Task)
            .where(open_clause, Task.due_at >= now, Task.due_at < week_end)
            .order_by(Task.due_at)
            .limit(SECTION_LIMIT)
        )
    )
    urgent_undated = list(
        await session.scalars(
            select(Task)
            .where(
                open_clause,
                Task.due_at.is_(None),
                Task.priority.in_([Priority.high, Priority.urgent]),
            )
            .order_by(Task.created_at.desc())
            .limit(SECTION_LIMIT)
        )
    )
    calendar = await calendar_service.calendar_range(
        session,
        CalendarQuery(
            start=datetime.combine(today, time(0), tzinfo=tz), end=week_end, include_tasks=False
        ),
    )
    commitments = list(
        await session.scalars(
            select(Commitment)
            .where(Commitment.status == CommitmentStatus.open)
            .order_by(Commitment.due_at.asc().nulls_last())
            .limit(SECTION_LIMIT)
        )
    )

    lines = [
        f"Now: {now.astimezone(tz).strftime('%A %d %B %Y, %H:%M')} ({tz.key}).",
        f"Open tasks: {open_count}. Overdue: {overdue_count}.",
        "",
        "Overdue tasks:" if overdue else "Overdue tasks: none",
        *(_task_line(t, tz) for t in overdue[:SECTION_LIMIT]),
        *(["- ...more; use search_tasks"] if overdue_count > SECTION_LIMIT else []),
        "",
        f"Tasks due in the next {UPCOMING_DAYS} days:"
        if upcoming
        else f"Tasks due in the next {UPCOMING_DAYS} days: none",
        *(_task_line(t, tz) for t in upcoming),
        "",
        "High-priority tasks with no due date:"
        if urgent_undated
        else "High-priority tasks with no due date: none",
        *(_task_line(t, tz) for t in urgent_undated),
        "",
        f"Events in the next {UPCOMING_DAYS} days:"
        if calendar.occurrences
        else f"Events in the next {UPCOMING_DAYS} days: none",
        *(
            f"- {local(o.starts_at, tz)}"
            + (f" to {local(o.ends_at, tz)}" if o.ends_at else "")
            + f": {o.title}"
            + (f" @ {o.location}" if o.location else "")
            for o in calendar.occurrences[: SECTION_LIMIT * 2]
        ),
        "",
        "Open commitments:" if commitments else "Open commitments: none",
        *(
            f"- [{c.id}] {c.title} ({c.direction.value}"
            + (f", due {local(c.due_at, tz)}" if c.due_at else "")
            + ")"
            for c in commitments
        ),
    ]
    return ContextSnapshot(
        text="\n".join(lines), open_tasks=open_count, overdue_tasks=overdue_count
    )
