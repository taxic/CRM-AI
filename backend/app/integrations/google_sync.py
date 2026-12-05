"""Importing from Google: calendar events, and emails with people you know.

Calendar (one-way, Google -> this app)
    Each selected calendar is read with Google's incremental sync: the first
    sync fetches events that ended up to GOOGLE_CALENDAR_PAST_DAYS ago, later
    syncs fetch only what changed. Every imported event points at a `sources`
    row (kind calendar, external id "google:<calendar>:<event>"), which is how
    a changed or deleted Google event finds its copy here. Imported events are
    a mirror: edit them in Google, since local edits are overwritten by the
    next change on Google's side.

    Repeating events keep their RRULE. Changed or cancelled single
    occurrences of a series are not imported (this app cannot store them yet).

Gmail (read-only)
    Emails from or to people already in the app (matched by email address)
    are recorded as interactions, so the history with each person is visible.
    Nobody is created from email: unknown senders are ignored. The assistant
    can also search and read mail live (see app/integrations/tools.py).
"""

import logging
import re
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, time, timedelta
from email.utils import getaddresses, parseaddr
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.integrations.google import GoogleSession, SyncTokenExpiredError
from app.models import Event, Integration, Interaction, Person, Source
from app.models.enums import (
    Actor,
    AttendeeResponse,
    EntityType,
    EventStatus,
    InteractionDirection,
    InteractionKind,
    ParticipantRole,
    SourceKind,
)
from app.schemas import entities as s
from app.schemas.provenance import SourceCreate
from app.services import suggestions
from app.services.entities import SERVICES
from app.services.provenance import create_source
from app.services.recurrence import RecurrenceError, get_zone, normalize_rule

logger = logging.getLogger(__name__)

ACTOR = Actor.integration
RESPONSES = {
    "needsAction": AttendeeResponse.needs_action,
    "accepted": AttendeeResponse.accepted,
    "tentative": AttendeeResponse.tentative,
    "declined": AttendeeResponse.declined,
}


@dataclass
class SyncResult:
    created: int = 0
    updated: int = 0
    deleted: int = 0
    skipped: int = 0
    emails: int = 0
    suggested: int = 0  # new contacts suggested from mail you sent
    notes: list[str] = field(default_factory=list)

    def summary(self) -> str | None:
        parts = []
        for label, n in (
            ("created", self.created),
            ("updated", self.updated),
            ("removed", self.deleted),
        ):
            if n:
                parts.append(f"{n} event{'s' if n != 1 else ''} {label}")
        if self.emails:
            parts.append(f"{self.emails} email{'s' if self.emails != 1 else ''} recorded")
        if self.suggested:
            parts.append(
                f"{self.suggested} new contact{'s' if self.suggested != 1 else ''} suggested"
            )
        return ", ".join(parts) or None


def calendar_external_id(calendar_id: str, event_id: str) -> str:
    return f"google:{calendar_id}:{event_id}"[:500]


# --- mapping a Google event ---------------------------------------------------------


def _until_local(rule: str, zone_name: str) -> str:
    """Google writes UNTIL in UTC ('...T235959Z'); this app wants local time."""

    def fix(match: re.Match) -> str:
        value = match.group(1)
        if not value.endswith("Z"):
            return match.group(0)
        instant = datetime.strptime(value, "%Y%m%dT%H%M%SZ").replace(tzinfo=UTC)
        local = instant.astimezone(get_zone(zone_name))
        return f"UNTIL={local.strftime('%Y%m%dT%H%M%S')}"

    return re.sub(r"UNTIL=([0-9TZ]+)", fix, rule, flags=re.IGNORECASE)


def recurrence_from(lines: list[str] | None, zone_name: str) -> tuple[str | None, str | None]:
    """(rule, note): the RRULE in this app's form, or None and why it was dropped."""
    for line in lines or []:
        if line.upper().startswith("RRULE:"):
            try:
                return normalize_rule(_until_local(line[6:], zone_name)), None
            except (RecurrenceError, ValueError) as exc:
                return None, f"repeat rule not supported ({exc}); imported as a single event"
    return None, None


def _parse_dt(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def event_fields(item: dict[str, Any], calendar_tz: str) -> tuple[dict[str, Any], str | None]:
    """EventCreate fields (without attendees) for a Google event, and a note
    when something could not be represented."""
    start, end = item.get("start") or {}, item.get("end") or {}
    zone_name = start.get("timeZone") or calendar_tz or "UTC"
    try:
        get_zone(zone_name)
    except RecurrenceError:
        zone_name = "UTC"
    zone = get_zone(zone_name)
    if "date" in start:
        all_day = True
        starts_at = datetime.combine(date.fromisoformat(start["date"]), time(), tzinfo=zone)
        ends_at = (
            datetime.combine(date.fromisoformat(end["date"]), time(), tzinfo=zone)
            if end.get("date")
            else starts_at + timedelta(days=1)
        )
    else:
        all_day = False
        starts_at = _parse_dt(start["dateTime"])
        ends_at = _parse_dt(end["dateTime"]) if end.get("dateTime") else None
    if ends_at is not None and ends_at < starts_at:
        ends_at = starts_at
    rule, note = recurrence_from(item.get("recurrence"), zone_name)
    status = EventStatus.tentative if item.get("status") == "tentative" else EventStatus.confirmed
    title = (item.get("summary") or "").strip() or "(no title)"
    return (
        {
            "title": title[:500],
            "description": (item.get("description") or "")[:50_000] or None,
            "location": (item.get("location") or "")[:500] or None,
            "starts_at": starts_at,
            "ends_at": ends_at,
            "all_day": all_day,
            "timezone": zone_name,
            "recurrence_rule": rule,
            "status": status,
        },
        note,
    )


async def people_by_email(session: AsyncSession, emails: set[str]) -> dict[str, Person]:
    emails = {e.lower() for e in emails if e}
    if not emails:
        return {}
    rows = await session.scalars(select(Person).where(func.lower(Person.email).in_(emails)))
    return {p.email.lower(): p for p in rows if p.email}


# --- calendar ------------------------------------------------------------------------


async def _event_for(session: AsyncSession, source: Source) -> Event | None:
    return await session.scalar(select(Event).where(Event.source_id == source.id).limit(1))


async def _existing_source(session: AsyncSession, external_id: str) -> Source | None:
    return await session.scalar(
        select(Source).where(Source.kind == SourceKind.calendar, Source.external_id == external_id)
    )


async def apply_event(
    session: AsyncSession,
    integration: Integration,
    calendar: dict[str, Any],
    item: dict[str, Any],
    result: SyncResult,
) -> None:
    service = SERVICES[EntityType.event]
    external_id = calendar_external_id(calendar["id"], item["id"])
    if item.get("status") == "cancelled":
        source = await _existing_source(session, external_id)
        event = await _event_for(session, source) if source else None
        if event is not None:
            await service.delete(session, event.id, ACTOR)
            result.deleted += 1
        return
    if item.get("recurringEventId"):
        # A changed occurrence of a repeating event: not representable yet.
        result.skipped += 1
        return

    fields, note = event_fields(item, calendar.get("timezone") or "UTC")
    if note:
        result.notes.append(f"{fields['title']}: {note}")
    attendees = item.get("attendees") or []
    people = await people_by_email(session, {a.get("email", "") for a in attendees})
    attendee_input = []
    seen = set()
    for a in attendees:
        person = people.get((a.get("email") or "").lower())
        if person is None or person.id in seen:
            continue
        seen.add(person.id)
        attendee_input.append(
            s.AttendeeInput(
                person_id=person.id,
                response=RESPONSES.get(a.get("responseStatus"), AttendeeResponse.needs_action),
            )
        )

    source, _ = await create_source(
        session,
        SourceCreate(
            kind=SourceKind.calendar,
            external_id=external_id,
            uri=item.get("htmlLink"),
            title=fields["title"],
            metadata={
                "integration_id": str(integration.id),
                "provider": "google",
                "calendar_id": calendar["id"],
                "calendar": calendar.get("name"),
            },
        ),
        ACTOR,
    )
    event = await _event_for(session, source)
    if event is None:
        await service.create(
            session,
            s.EventCreate(**fields, attendees=attendee_input, source_id=source.id),
            ACTOR,
        )
        result.created += 1
    else:
        before = event.updated_at
        await service.update(
            session, event.id, s.EventUpdate(**fields, attendees=attendee_input), ACTOR
        )
        if event.updated_at != before:
            result.updated += 1


async def sync_calendar(
    session: AsyncSession,
    google: GoogleSession,
    integration: Integration,
    calendar: dict[str, Any],
    settings: Settings,
    now: datetime,
    result: SyncResult,
) -> None:
    state = dict(integration.state or {})
    tokens = dict(state.get("calendar_sync") or {})
    sync_token = tokens.get(calendar["id"])
    time_min = now - timedelta(days=settings.google_calendar_past_days)
    page: str | None = None
    while True:
        try:
            body = await google.events_page(
                calendar["id"], sync_token=sync_token, page_token=page, time_min=time_min
            )
        except SyncTokenExpiredError:
            if sync_token is None:
                raise
            sync_token, page = None, None  # Google wants a full sync again
            continue
        for item in body.get("items", []):
            async with session.begin_nested():
                await apply_event(session, integration, calendar, item, result)
        page = body.get("nextPageToken")
        if not page:
            if body.get("nextSyncToken"):
                tokens[calendar["id"]] = body["nextSyncToken"]
            break
    state["calendar_sync"] = tokens
    integration.state = state


async def refresh_calendar_list(google: GoogleSession, integration: Integration) -> None:
    """Update the list of calendars, keeping which ones were selected. New
    accounts start with only the primary calendar selected."""
    config = dict(integration.config or {})
    known = {c["id"]: c for c in config.get("calendars") or []}
    fresh = []
    for item in await google.calendars():
        previous = known.get(item["id"])
        fresh.append(
            {
                "id": item["id"],
                "name": item.get("summaryOverride") or item.get("summary") or item["id"],
                "primary": bool(item.get("primary")),
                "timezone": item.get("timeZone") or "UTC",
                "selected": previous["selected"] if previous else bool(item.get("primary")),
            }
        )
    fresh.sort(key=lambda c: (not c["primary"], c["name"].lower()))
    config["calendars"] = fresh
    integration.config = config


async def remove_calendar_events(
    session: AsyncSession, integration: Integration, calendar_id: str | None = None
) -> int:
    """Delete the events imported by this integration (one calendar, or all)."""
    stmt = (
        select(Event.id)
        .join(Source, Event.source_id == Source.id)
        .where(
            Source.kind == SourceKind.calendar,
            Source.meta["integration_id"].astext == str(integration.id),
        )
    )
    if calendar_id is not None:
        stmt = stmt.where(Source.meta["calendar_id"].astext == calendar_id)
    service = SERVICES[EntityType.event]
    ids = list(await session.scalars(stmt))
    for ident in ids:
        await service.delete(session, ident, ACTOR)
    return len(ids)


async def count_imported(session: AsyncSession, integration: Integration) -> dict[str, int]:
    out = {}
    for name, model, kind in (
        ("events", Event, SourceKind.calendar),
        ("emails", Interaction, SourceKind.email),
    ):
        out[name] = (
            await session.execute(
                select(func.count(model.id))
                .join(Source, model.source_id == Source.id)
                .where(
                    Source.kind == kind,
                    Source.meta["integration_id"].astext == str(integration.id),
                )
            )
        ).scalar_one()
    return out


# --- gmail ---------------------------------------------------------------------------


def headers_of(message: dict[str, Any]) -> dict[str, str]:
    return {
        h["name"].lower(): h["value"]
        for h in (message.get("payload") or {}).get("headers", [])
        if "name" in h and "value" in h
    }


def message_time(message: dict[str, Any]) -> datetime:
    if message.get("internalDate"):
        return datetime.fromtimestamp(int(message["internalDate"]) / 1000, tz=UTC)
    return datetime.now(UTC)


async def import_message(
    session: AsyncSession,
    integration: Integration,
    message: dict[str, Any],
    result: SyncResult,
) -> None:
    external_id = f"gmail:{message['id']}"
    exists = await session.scalar(
        select(Source.id).where(Source.kind == SourceKind.email, Source.external_id == external_id)
    )
    if exists is not None:
        return
    h = headers_of(message)
    sender = parseaddr(h.get("from", ""))[1].lower()
    recipients = {
        addr.lower() for _, addr in getaddresses([h.get("to", ""), h.get("cc", "")]) if addr
    }
    me = (integration.account or "").lower()
    people = await people_by_email(session, {sender, *recipients} - {me})
    outbound = bool(me) and sender == me
    if outbound:
        # Someone you write to who is not in the app: suggest adding them (Phase 8).
        names = {addr.lower(): name for name, addr in getaddresses([h.get("to", "")]) if addr}
        for addr in sorted(set(names) - set(people) - {me}):
            if await suggestions.record_new_contact(
                session, email=addr, name=names[addr], source_id=None, at=message_time(message)
            ):
                result.suggested += 1
    if not people:
        return
    participants: dict[Any, ParticipantRole] = {}
    if sender in people:
        participants[people[sender].id] = ParticipantRole.sender
    for addr in recipients:
        if addr in people and people[addr].id not in participants:
            participants[people[addr].id] = ParticipantRole.recipient
    subject = (h.get("subject") or "").strip() or "(no subject)"
    source, _ = await create_source(
        session,
        SourceCreate(
            kind=SourceKind.email,
            external_id=external_id,
            uri=f"https://mail.google.com/mail/u/0/#all/{message['id']}",
            title=subject[:500],
            excerpt=(message.get("snippet") or "")[:50_000] or None,
            captured_at=message_time(message),
            metadata={
                "integration_id": str(integration.id),
                "provider": "google",
                "from": h.get("from"),
                "to": h.get("to"),
                "thread_id": message.get("threadId"),
            },
        ),
        ACTOR,
    )
    await SERVICES[EntityType.interaction].create(
        session,
        s.InteractionCreate(
            kind=InteractionKind.email,
            direction=InteractionDirection.outbound if outbound else InteractionDirection.inbound,
            occurred_at=message_time(message),
            title=subject[:500],
            summary=message.get("snippet") or None,
            participants=[
                s.ParticipantInput(person_id=pid, role=role) for pid, role in participants.items()
            ],
            source_id=source.id,
        ),
        ACTOR,
    )
    result.emails += 1


async def sync_gmail(
    session: AsyncSession,
    google: GoogleSession,
    integration: Integration,
    settings: Settings,
    now: datetime,
    result: SyncResult,
) -> None:
    state = dict(integration.state or {})
    last = state.get("gmail_after")
    if last:
        # An hour of overlap: Gmail's after: filter is by second, and mail can
        # arrive late. Already imported messages are skipped.
        since = datetime.fromisoformat(last) - timedelta(hours=1)
    else:
        since = now - timedelta(days=settings.google_gmail_import_days)
    query = f"after:{int(since.timestamp())} -in:chats"
    ids = await google.gmail_list(query, settings.google_gmail_max_messages)
    for message_id in ids:
        message = await google.gmail_message(message_id)
        async with session.begin_nested():
            await import_message(session, integration, message, result)
    state["gmail_after"] = now.isoformat()
    integration.state = state


# --- one sync ---------------------------------------------------------------------------


async def sync(
    session: AsyncSession, settings: Settings, integration: Integration, now: datetime
) -> SyncResult:
    google = GoogleSession(settings, integration, clock=lambda: now)
    result = SyncResult()
    config = integration.config or {}
    if config.get("calendar"):
        await refresh_calendar_list(google, integration)
        for calendar in integration.config.get("calendars", []):
            if calendar.get("selected"):
                await sync_calendar(session, google, integration, calendar, settings, now, result)
    if config.get("gmail"):
        await sync_gmail(session, google, integration, settings, now, result)
    if result.skipped:
        result.notes.append(
            f"{result.skipped} changed occurrence(s) of repeating events were not imported"
        )
    return result
