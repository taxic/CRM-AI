"""Context retrieval: a compact snapshot of what matters right now.

Sent with every request so the assistant can answer common questions ("what
is overdue?", "what's on this week?") without any tool calls. This matters
most for models that cannot call tools at all. Anything beyond the snapshot
is fetched with the read tools.

Since Phase 5 each request also carries what the assistant remembers: the
user's standing preferences and instructions, and the memories and records
that best match the message (`recall`).
"""

from dataclasses import dataclass
from datetime import datetime, time, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.agent.tools import OPEN_STATUSES, local
from app.models import Commitment, Memory, Task
from app.models.enums import CommitmentStatus, EntityType, MemoryKind, MemoryStatus, Priority
from app.schemas.calendar import CalendarQuery
from app.services import calendar as calendar_service
from app.services import entities as svc
from app.services import fitness, fitness_insights
from app.services.search import SearchEngine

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
    health = fitness_insights.as_lines(
        await fitness_insights.overview(session, today),
        (await fitness.get_settings(session)).units,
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
        *(["", "Health and training:", *health] if health else []),
    ]
    return ContextSnapshot(
        text="\n".join(lines), open_tasks=open_count, overdue_tasks=overdue_count
    )


# --- long-term memory (Phase 5) ---------------------------------------------


@dataclass
class Recall:
    """Memories and records added to the context for one message."""

    text: str
    items: list[dict[str, str]]  # {entity_type, id, title}, shown under the answer


async def recall(
    session: AsyncSession,
    engine: SearchEngine,
    message: str,
    *,
    standing_limit: int,
    hit_limit: int,
    now: datetime,
) -> Recall:
    """Standing preferences and instructions (always), plus the memories and
    records that best match the message (by meaning when an embedding model
    is available, else by keyword)."""
    standing = (
        list(
            await session.scalars(
                select(Memory)
                .where(
                    Memory.status == MemoryStatus.active,
                    Memory.kind.in_([MemoryKind.preference, MemoryKind.instruction]),
                )
                .order_by(Memory.updated_at.desc())
                .limit(standing_limit)
            )
        )
        if standing_limit
        else []
    )
    seen = {(EntityType.memory, m.id) for m in standing}
    hits = []
    if hit_limit and message.strip():
        result = await engine.search(session, message, limit=hit_limit + len(seen))
        hits = [h for h in result.hits if (h.entity_type, h.id) not in seen][:hit_limit]

    memory_hits = [h for h in hits if h.entity_type == EntityType.memory]
    record_hits = [h for h in hits if h.entity_type != EntityType.memory]
    lines: list[str] = []
    if standing or memory_hits:
        lines.append("Things you remember (ids for update_memory):")
        lines += [f"- [{m.id}] ({m.kind.value}) {m.content}" for m in standing]
        lines += [f"- [{h.id}] {h.snippet.removeprefix('Memory ')}" for h in memory_hits]
    else:
        lines.append("Things you remember: nothing relevant yet")
    if record_hits:
        lines += ["", "Records that may be related to the message (check before relying on them):"]
        lines += [f"- {h.entity_type.value} [{h.id}]: {h.snippet}" for h in record_hits]

    recalled_memory_ids = [m.id for m in standing] + [h.id for h in memory_hits]
    if recalled_memory_ids:
        # Bookkeeping, not an edit: keep updated_at (and the audit log) unchanged.
        await session.execute(
            update(Memory)
            .where(Memory.id.in_(recalled_memory_ids))
            .values(last_recalled_at=now, updated_at=Memory.updated_at)
        )
    items = [
        {"entity_type": "memory", "id": str(m.id), "title": svc.memories.label(m)} for m in standing
    ] + [{"entity_type": h.entity_type.value, "id": str(h.id), "title": h.title} for h in hits]
    return Recall(text="\n".join(lines), items=items)
