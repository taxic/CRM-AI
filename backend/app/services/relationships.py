"""Relationship intelligence: how you stand with each person.

For every person this works out, from interactions (emails, calls, notes...)
and past meetings:

* when you were last in touch, and how often in the last 90 days;
* the rhythm to keep: the person's own "keep in touch every N days" when set,
  otherwise the typical gap between contacts over the last year (needs at
  least three contacts), with some slack because it is only a guess;
* a health status: `ok`, `due_soon` (80% of the rhythm has passed),
  `overdue`, or `unknown` (no rhythm set and too little history);
* the next meeting with them and the open commitments both ways.

Like prioritisation, these are plain rules over the data, explained in words.
"""

import statistics
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import (
    Commitment,
    Event,
    EventAttendee,
    Interaction,
    InteractionParticipant,
    Person,
)
from app.models.enums import CommitmentStatus, EventStatus, PersonStatus
from app.services.priorities import upcoming_meetings
from app.services.recurrence import occurrences

HISTORY_DAYS = 365
# An inferred rhythm is only a guess: allow this much longer before "overdue".
INFERRED_SLACK = 1.5
MIN_INFERRED_DAYS = 7
MAX_INFERRED_DAYS = 180
DUE_SOON = 0.8


@dataclass
class Health:
    person_id: uuid.UUID
    name: str
    last_contact_at: datetime | None = None
    last_contact_title: str | None = None
    contacts_90d: int = 0
    cadence_days: int | None = None
    cadence_source: str | None = None  # "set" | "inferred"
    status: str = "unknown"
    days_since: int | None = None
    due_in_days: int | None = None  # negative when overdue
    next_meeting_at: datetime | None = None
    owed_by_me: int = 0
    owed_to_me: int = 0
    reasons: list[str] = field(default_factory=list)


def inferred_cadence(contact_days: list[datetime]) -> int | None:
    """Typical gap in days between contacts (median), if there are enough."""
    days = sorted({d.date() for d in contact_days})
    if len(days) < 3:
        return None
    gaps = [(b - a).days for a, b in zip(days, days[1:], strict=False)]
    gap = statistics.median(gaps)
    return int(min(max(gap, MIN_INFERRED_DAYS), MAX_INFERRED_DAYS))


def assess(h: Health, contacts: list[datetime], contact_every: int | None, now: datetime) -> Health:
    """Fill in cadence, status and reasons from the contact history."""
    if contact_every:
        h.cadence_days, h.cadence_source = contact_every, "set"
        limit = float(contact_every)
    else:
        guess = inferred_cadence(contacts)
        if guess is None:
            h.status = "unknown"
            if h.last_contact_at is None:
                h.reasons.append("No contact recorded yet")
            return h
        h.cadence_days, h.cadence_source = guess, "inferred"
        limit = guess * INFERRED_SLACK
    if h.last_contact_at is None:
        h.status = "overdue"
        h.reasons.append(f"Keep in touch every {h.cadence_days} days; no contact recorded yet")
        return h
    since = (now - h.last_contact_at).total_seconds() / 86400
    h.days_since = int(since)
    h.due_in_days = int(limit - since)
    every = f"every {h.cadence_days} days" + (
        " (usual rhythm)" if h.cadence_source == "inferred" else ""
    )
    if since > limit:
        h.status = "overdue"
        h.reasons.append(f"Last in touch {h.days_since} days ago; you usually talk {every}")
    elif since >= limit * DUE_SOON:
        h.status = "due_soon"
        h.reasons.append(f"Due for a catch-up in {max(h.due_in_days, 0)} days ({every})")
    else:
        h.status = "ok"
    if h.next_meeting_at is not None and h.status != "ok":
        h.reasons.append("A meeting is already planned")
    return h


async def _contacts(
    session: AsyncSession, person_ids: list[uuid.UUID], now: datetime
) -> dict[uuid.UUID, list[tuple[datetime, str | None]]]:
    """Interactions and past meetings per person over the last year."""
    since = now - timedelta(days=HISTORY_DAYS)
    out: dict[uuid.UUID, list[tuple[datetime, str | None]]] = {p: [] for p in person_ids}
    rows = await session.execute(
        select(InteractionParticipant.person_id, Interaction.occurred_at, Interaction.title)
        .join(Interaction, Interaction.id == InteractionParticipant.interaction_id)
        .where(
            InteractionParticipant.person_id.in_(person_ids),
            Interaction.occurred_at >= since,
            Interaction.occurred_at <= now,
        )
    )
    for person_id, at, title in rows:
        out[person_id].append((at, title))
    # Past meetings count as contact (each occurrence of a repeating one).
    meetings = await session.execute(
        select(EventAttendee.person_id, Event)
        .join(Event, Event.id == EventAttendee.event_id)
        .where(
            EventAttendee.person_id.in_(person_ids),
            Event.status != EventStatus.cancelled,
            Event.starts_at <= now,
        )
    )
    for person_id, event in meetings:
        for occ in occurrences(
            starts_at=event.starts_at,
            ends_at=event.ends_at,
            timezone=event.timezone,
            rule=event.recurrence_rule,
            window_start=since,
            window_end=now,
            limit=400,
        ):
            if occ.starts_at <= now:
                out[person_id].append((occ.starts_at, event.title))
    return out


async def health_for(
    session: AsyncSession, people: list[Person], now: datetime, tz: ZoneInfo
) -> list[Health]:
    ids = [p.id for p in people]
    if not ids:
        return []
    contacts = await _contacts(session, ids, now)
    meetings = await upcoming_meetings(session, now, now + timedelta(days=60), tz)
    owed = await session.execute(
        select(Commitment.person_id, Commitment.direction, func.count(Commitment.id))
        .where(Commitment.person_id.in_(ids), Commitment.status == CommitmentStatus.open)
        .group_by(Commitment.person_id, Commitment.direction)
    )
    owed_map: dict[tuple[uuid.UUID, str], int] = {
        (pid, direction.value): n for pid, direction, n in owed
    }
    out = []
    for p in people:
        items = sorted(contacts.get(p.id, []), key=lambda c: c[0])
        h = Health(person_id=p.id, name=p.name)
        if items:
            h.last_contact_at, h.last_contact_title = items[-1]
        h.contacts_90d = sum(1 for at, _ in items if at >= now - timedelta(days=90))
        upcoming = meetings.get(p.id)
        h.next_meeting_at = min(upcoming) if upcoming else None
        h.owed_by_me = owed_map.get((p.id, "outgoing"), 0)
        h.owed_to_me = owed_map.get((p.id, "incoming"), 0)
        out.append(assess(h, [at for at, _ in items], p.contact_every_days, now))
    return out


STATUS_ORDER = {"overdue": 0, "due_soon": 1, "ok": 2, "unknown": 3}


async def all_health(
    session: AsyncSession, now: datetime, tz: ZoneInfo, *, limit: int = 1000
) -> list[Health]:
    """Every active person, most in need of attention first."""
    people = list(
        await session.scalars(
            select(Person)
            .where(Person.status == PersonStatus.active)
            .order_by(func.lower(Person.name))
            .limit(limit)
        )
    )
    result = await health_for(session, people, now, tz)
    far = datetime.min.replace(tzinfo=now.tzinfo)
    result.sort(
        key=lambda h: (
            STATUS_ORDER[h.status],
            h.due_in_days if h.due_in_days is not None else 10**6,
            -(h.last_contact_at or far).timestamp() if h.last_contact_at else 0,
            h.name.lower(),
        )
    )
    return result
