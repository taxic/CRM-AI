"""Prioritisation: which open tasks matter most right now, and why.

Scoring is a transparent set of rules, not a model call, so the order is
predictable, instant and works with any (or no) local model. Every point a
task gets comes with a reason in words, shown next to it in the UI and given
to the assistant.

    overdue            +50, +3 per day late (up to 10 days)
    due today          +40      due tomorrow +25    within 3 days +15    within a week +8
    priority           urgent +35   high +20   normal +5   low 0
    in progress        +10 (finish what is started)
    waiting            -15 (on someone else)
    project deadline   +12 when its project's target date is within a week or past
    meeting soon       +10 when it is linked to someone you meet in the next two days
    lingering          +2 per week open without a due date (up to +10)
"""

import uuid
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import EntityLink, Event, EventAttendee, Person, Project, Task
from app.models.enums import EntityType, EventStatus, Priority, TaskStatus
from app.services.recurrence import occurrences

OPEN = [TaskStatus.todo, TaskStatus.in_progress, TaskStatus.waiting]
PRIORITY_POINTS = {Priority.urgent: 35, Priority.high: 20, Priority.normal: 5, Priority.low: 0}
MAX_TASKS = 1000


@dataclass
class TaskSignals:
    """What is known about a task besides its own fields."""

    project_name: str | None = None
    project_target: date | None = None
    # Linked people you meet soon: (name, local start of the meeting).
    meetings: list[tuple[str, datetime]] = field(default_factory=list)


@dataclass
class Scored:
    task: Task
    score: int
    reasons: list[str]


def _day_word(day: date, today: date) -> str:
    delta = (day - today).days
    if delta == 0:
        return "today"
    if delta == 1:
        return "tomorrow"
    if 1 < delta < 7:
        return day.strftime("%A")
    return day.strftime("%d %b").lstrip("0")


def score_task(task: Task, now: datetime, tz: ZoneInfo, signals: TaskSignals) -> Scored:
    score = 0
    reasons: list[str] = []
    today = now.astimezone(tz).date()

    if task.due_at is not None:
        due_day = task.due_at.astimezone(tz).date()
        if task.due_at < now:
            days = (today - due_day).days
            score += 50 + 3 * min(days, 10)
            reasons.append(
                "Overdue since today"
                if days == 0
                else f"Overdue {days} day{'s' if days != 1 else ''}"
            )
        else:
            days = (due_day - today).days
            if days == 0:
                score += 40
                reasons.append(f"Due today {task.due_at.astimezone(tz):%H:%M}")
            elif days == 1:
                score += 25
                reasons.append("Due tomorrow")
            elif days <= 3:
                score += 15
                reasons.append(f"Due {_day_word(due_day, today)}")
            elif days <= 7:
                score += 8
                reasons.append(f"Due {_day_word(due_day, today)}")

    points = PRIORITY_POINTS[task.priority]
    score += points
    if task.priority in (Priority.urgent, Priority.high):
        reasons.append(f"{task.priority.value.capitalize()} priority")

    if task.status == TaskStatus.in_progress:
        score += 10
        reasons.append("In progress")
    elif task.status == TaskStatus.waiting:
        score -= 15
        reasons.append("Waiting on someone")

    if signals.project_target is not None:
        days = (signals.project_target - today).days
        if days <= 7:
            score += 12
            when = "overdue" if days < 0 else f"due {_day_word(signals.project_target, today)}"
            reasons.append(f"Project '{signals.project_name}' {when}")

    if signals.meetings:
        name, start = min(signals.meetings, key=lambda m: m[1])
        score += 10
        reasons.append(f"Meeting {name} {_day_word(start.date(), today)} {start:%H:%M}")

    if task.due_at is None and task.created_at is not None:
        weeks = (now - task.created_at).days // 7
        if weeks >= 2:
            score += 2 * min(weeks, 5)
            reasons.append(f"Open for {weeks} weeks")

    return Scored(task, score, reasons)


async def upcoming_meetings(
    session: AsyncSession, start: datetime, end: datetime, tz: ZoneInfo
) -> dict[uuid.UUID, list[datetime]]:
    """person id -> local start times of meetings with them in [start, end)."""
    rows = await session.execute(
        select(Event, EventAttendee.person_id)
        .join(EventAttendee, EventAttendee.event_id == Event.id)
        .where(
            Event.status != EventStatus.cancelled,
            Event.starts_at < end,
            or_(Event.recurrence_rule.is_not(None), Event.starts_at >= start - timedelta(days=1)),
        )
    )
    out: dict[uuid.UUID, list[datetime]] = {}
    for event, person_id in rows:
        for occ in occurrences(
            starts_at=event.starts_at,
            ends_at=event.ends_at,
            timezone=event.timezone,
            rule=event.recurrence_rule,
            window_start=start,
            window_end=end,
            limit=5,
        ):
            if occ.starts_at >= start:
                out.setdefault(person_id, []).append(occ.starts_at.astimezone(tz))
    return out


async def prioritised(
    session: AsyncSession, now: datetime, tz: ZoneInfo, *, limit: int = 20
) -> tuple[list[Scored], int]:
    """Open tasks, best first. Returns (top `limit`, total open)."""
    tasks = list(
        await session.scalars(
            select(Task).where(Task.status.in_(OPEN)).order_by(Task.id).limit(MAX_TASKS)
        )
    )
    if not tasks:
        return [], 0
    projects = {
        p.id: p
        for p in await session.scalars(
            select(Project).where(Project.id.in_({t.project_id for t in tasks if t.project_id}))
        )
    }
    # Tasks linked to people (either direction), and who you meet in the next two days.
    task_ids = [t.id for t in tasks]
    links = await session.execute(
        select(EntityLink.from_id, EntityLink.to_id, EntityLink.from_type).where(
            or_(
                (EntityLink.from_type == EntityType.task)
                & (EntityLink.to_type == EntityType.person)
                & EntityLink.from_id.in_(task_ids),
                (EntityLink.from_type == EntityType.person)
                & (EntityLink.to_type == EntityType.task)
                & EntityLink.to_id.in_(task_ids),
            )
        )
    )
    people_of: dict[uuid.UUID, set[uuid.UUID]] = {}
    for from_id, to_id, from_type in links:
        task_id, person_id = (from_id, to_id) if from_type == EntityType.task else (to_id, from_id)
        people_of.setdefault(task_id, set()).add(person_id)
    meetings: dict[uuid.UUID, list[datetime]] = {}
    names: dict[uuid.UUID, str] = {}
    if people_of:
        meetings = await upcoming_meetings(session, now, now + timedelta(days=2), tz)
        wanted = {p for ps in people_of.values() for p in ps if p in meetings}
        if wanted:
            names = dict(
                (await session.execute(select(Person.id, Person.name).where(Person.id.in_(wanted))))
                .tuples()
                .all()
            )

    scored = []
    for t in tasks:
        project = projects.get(t.project_id) if t.project_id else None
        signals = TaskSignals(
            project_name=project.name if project else None,
            project_target=project.target_date if project else None,
            meetings=[
                (names[p], start)
                for p in people_of.get(t.id, ())
                if p in names
                for start in meetings.get(p, [])
            ],
        )
        scored.append(score_task(t, now, tz, signals))
    far = datetime.max.replace(tzinfo=now.tzinfo)
    scored.sort(key=lambda x: (-x.score, x.task.due_at or far, x.task.title.lower()))
    return scored[:limit], len(tasks)
