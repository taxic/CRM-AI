"""The daily briefing: one page with what matters today.

Sections (all computed from the data, no model needed):

    agenda        today's meetings and events, with who attends
    priorities    the top open tasks with their reasons (app/services/priorities.py)
    commitments   promises due within a week or overdue, both ways
    people        who you are overdue to be in touch with
    follow_ups    the newest pending suggestions, and counts per kind
    approvals     changes waiting for your approval

On top of that, when a chat model is configured (and BRIEFING_SUMMARY is on),
the model writes a short summary from those sections. If the model is not
available the briefing is complete without it, and says why.

A briefing is stored per local date and time zone, and rebuilt on request.
"""

import json
import logging
from datetime import date, datetime, time, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from sqlalchemy import func, or_, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.llm.base import ChatMessage, ModelProvider, ModelProviderError
from app.models import Briefing, Commitment, Person, Task
from app.models.enums import CommitmentStatus, TaskStatus
from app.schemas.calendar import CalendarQuery
from app.services import suggestions as suggestion_service
from app.services.calendar import calendar_range
from app.services.priorities import prioritised
from app.services.relationships import all_health

logger = logging.getLogger(__name__)

TOP_TASKS = 7
TOP_PEOPLE = 5
TOP_FOLLOW_UPS = 6

SUMMARY_PROMPT = """You write the user's morning briefing: 3 to 5 short sentences, plain text,
no lists, no greeting. Say what the day looks like (meetings), the one or two things to do
first and why, and anyone waiting on the user. Use only the facts given; do not invent.
Write in the second person ("You have...")."""


def _iso(dt: datetime | None) -> str | None:
    return dt.isoformat() if dt else None


async def build(session: AsyncSession, now: datetime, tz: ZoneInfo) -> dict[str, Any]:
    """The briefing's sections for the local day of `now`."""
    today = now.astimezone(tz).date()
    start = datetime.combine(today, time(0), tzinfo=tz)
    end = start + timedelta(days=1)

    cal = await calendar_range(session, CalendarQuery(start=start, end=end, include_tasks=False))
    from app.models import Event

    attendees: dict[Any, list[str]] = {}
    event_ids = {o.event_id for o in cal.occurrences}
    if event_ids:
        for event in await session.scalars(select(Event).where(Event.id.in_(event_ids))):
            ids = [a.person_id for a in event.attendees]
            if ids:
                rows = await session.execute(select(Person.name).where(Person.id.in_(ids)))
                attendees[event.id] = sorted(rows.scalars())
    agenda = [
        {
            "event_id": str(o.event_id),
            "title": o.title,
            "starts_at": _iso(o.starts_at),
            "ends_at": _iso(o.ends_at),
            "all_day": o.all_day,
            "location": o.location,
            "people": attendees.get(o.event_id, []),
        }
        for o in cal.occurrences
        if o.status.value != "cancelled"
    ]

    top, open_total = await prioritised(session, now, tz, limit=TOP_TASKS)
    open_clause = Task.status.in_([TaskStatus.todo, TaskStatus.in_progress, TaskStatus.waiting])
    overdue = (
        await session.execute(select(func.count(Task.id)).where(open_clause, Task.due_at < now))
    ).scalar_one()
    due_today = (
        await session.execute(
            select(func.count(Task.id)).where(open_clause, Task.due_at >= now, Task.due_at < end)
        )
    ).scalar_one()

    soon = now + timedelta(days=7)
    commitments = list(
        await session.scalars(
            select(Commitment)
            .where(
                Commitment.status == CommitmentStatus.open,
                or_(Commitment.due_at.is_(None), Commitment.due_at < soon),
            )
            .order_by(Commitment.due_at.asc().nulls_last(), Commitment.created_at)
            .limit(30)
        )
    )
    names = {}
    if commitments:
        ids = {c.person_id for c in commitments if c.person_id}
        if ids:
            rows = await session.execute(select(Person.id, Person.name).where(Person.id.in_(ids)))
            names = dict(rows.tuples().all())

    def commitment_view(c: Commitment) -> dict[str, Any]:
        return {
            "id": str(c.id),
            "title": c.title,
            "person": names.get(c.person_id),
            "person_id": str(c.person_id) if c.person_id else None,
            "due_at": _iso(c.due_at),
            "overdue": bool(c.due_at and c.due_at < now),
        }

    dated = [c for c in commitments if c.due_at is not None]
    people = [h for h in await all_health(session, now, tz) if h.status == "overdue"]
    follow_ups, _ = await suggestion_service.list_pending(session, now, limit=TOP_FOLLOW_UPS)
    from app.agent.approvals import pending_count

    return {
        "date": today.isoformat(),
        "timezone": tz.key,
        "generated_at": now.isoformat(),
        "agenda": agenda,
        "tasks": {
            "open": open_total,
            "overdue": overdue,
            "due_today": due_today,
            "top": [
                {
                    "id": str(x.task.id),
                    "title": x.task.title,
                    "status": x.task.status.value,
                    "priority": x.task.priority.value,
                    "due_at": _iso(x.task.due_at),
                    "score": x.score,
                    "reasons": x.reasons,
                }
                for x in top
            ],
        },
        "commitments": {
            "owed_by_me": [commitment_view(c) for c in dated if c.direction.value == "outgoing"][
                :10
            ],
            "owed_to_me": [commitment_view(c) for c in dated if c.direction.value == "incoming"][
                :10
            ],
        },
        "people": [
            {
                "person_id": str(h.person_id),
                "name": h.name,
                "last_contact_at": _iso(h.last_contact_at),
                "reasons": h.reasons,
            }
            for h in people[:TOP_PEOPLE]
        ],
        "follow_ups": {
            "counts": await suggestion_service.counts(session, now),
            "items": [
                {"id": str(x.id), "kind": x.kind.value, "title": x.title, "reason": x.reason}
                for x in follow_ups
            ],
        },
        "approvals": await pending_count(session),
    }


def as_text(content: dict[str, Any], tz: ZoneInfo) -> str:
    """The sections as plain text: the model's input, and the inbox fallback."""

    def hm(value: str | None) -> str:
        return datetime.fromisoformat(value).astimezone(tz).strftime("%H:%M") if value else ""

    def day(value: str | None) -> str:
        if not value:
            return ""
        return datetime.fromisoformat(value).astimezone(tz).strftime("%a %d %b")

    lines = [f"Briefing for {date.fromisoformat(content['date']):%A %d %B %Y}"]
    agenda = content["agenda"]
    lines.append(f"\nMeetings today ({len(agenda)}):" if agenda else "\nNo meetings today.")
    for e in agenda:
        when = "all day" if e["all_day"] else f"{hm(e['starts_at'])}-{hm(e['ends_at'])}"
        who = f" with {', '.join(e['people'])}" if e["people"] else ""
        lines.append(f"- {when} {e['title']}{who}")
    t = content["tasks"]
    lines.append(
        f"\nTasks: {t['open']} open, {t['overdue']} overdue, {t['due_today']} more due today."
    )
    if t["top"]:
        lines.append("Do first:")
        for x in t["top"]:
            why = f" ({'; '.join(x['reasons'])})" if x["reasons"] else ""
            lines.append(f"- {x['title']}{why}")
    c = content["commitments"]
    if c["owed_by_me"]:
        lines.append("\nYou promised:")
        for x in c["owed_by_me"]:
            to = f" to {x['person']}" if x["person"] else ""
            lines.append(
                f"- {x['title']}{to}, {'overdue since' if x['overdue'] else 'due'} "
                f"{day(x['due_at'])}"
            )
    if c["owed_to_me"]:
        lines.append("\nWaiting on others:")
        for x in c["owed_to_me"]:
            by = f"{x['person']}: " if x["person"] else ""
            lines.append(
                f"- {by}{x['title']}, {'overdue since' if x['overdue'] else 'due'} "
                f"{day(x['due_at'])}"
            )
    if content["people"]:
        lines.append("\nPeople to get back in touch with:")
        for p in content["people"]:
            lines.append(f"- {p['name']}: {'; '.join(p['reasons'])}")
    f = content["follow_ups"]
    if f["items"]:
        lines.append(f"\nFollow-ups suggested ({sum(f['counts'].values())}):")
        for x in f["items"]:
            lines.append(f"- {x['title']}")
    if content["approvals"]:
        lines.append(f"\n{content['approvals']} change(s) waiting for your approval.")
    return "\n".join(lines)


async def summarise(
    provider: ModelProvider, settings: Settings, content: dict[str, Any], tz: ZoneInfo
) -> tuple[str | None, str | None]:
    """(summary, problem). Never raises: the briefing works without a summary."""
    model = settings.model_chat
    if not settings.briefing_summary:
        return None, None
    if not model:
        return None, "No chat model is configured, so there is no written summary."
    try:
        reply = await provider.chat(
            model,
            [
                ChatMessage(role="system", content=SUMMARY_PROMPT),
                ChatMessage(role="user", content=as_text(content, tz)),
            ],
            temperature=0.3,
        )
    except ModelProviderError as exc:
        logger.warning("Briefing summary failed: %s", exc)
        return None, f"The model could not write a summary: {exc}"
    text = (reply.message.content or "").strip()
    # Reasoning models may include their thinking; keep only the answer.
    if "</think>" in text:
        text = text.rsplit("</think>", 1)[1].strip()
    return (text[:3000] or None), (None if text else "The model returned an empty summary.")


async def generate(
    session: AsyncSession,
    settings: Settings,
    provider: ModelProvider | None,
    now: datetime,
    tz: ZoneInfo,
    *,
    with_summary: bool,
) -> Briefing:
    """Build today's briefing and store it (replacing an earlier one for the day).

    Without `with_summary`, a summary written earlier the same day is kept.
    """
    content = await build(session, now, tz)
    day = date.fromisoformat(content["date"])
    existing = await session.scalar(
        select(Briefing).where(Briefing.day == day, Briefing.timezone == tz.key)
    )
    summary, problem, model = None, None, None
    if with_summary and provider is not None:
        summary, problem = await summarise(provider, settings, content, tz)
        model = settings.model_chat if summary else None
    elif existing is not None:
        summary, problem, model = existing.summary, existing.summary_error, existing.model
    values = {
        "day": day,
        "timezone": tz.key,
        "content": json.loads(json.dumps(content)),
        "summary": summary,
        "summary_error": problem,
        "model": model,
        "generated_at": now,
        "updated_at": now,
    }
    stmt = insert(Briefing).values(**values)
    await session.execute(
        stmt.on_conflict_do_update(
            index_elements=["day", "timezone"],
            set_={k: stmt.excluded[k] for k in values if k not in ("day", "timezone")},
        )
    )
    await session.flush()
    briefing = await session.scalar(
        select(Briefing)
        .where(Briefing.day == day, Briefing.timezone == tz.key)
        .execution_options(populate_existing=True)
    )
    return briefing
