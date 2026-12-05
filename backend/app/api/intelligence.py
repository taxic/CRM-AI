"""Phase 8 API: priorities, relationships, follow-up suggestions and the briefing.

GET    /api/priorities                    open tasks, most important first, with reasons
GET    /api/relationships                 everyone, most in need of attention first
GET    /api/people/{id}/insights          one person: health, timeline, meetings, promises
GET    /api/suggestions                   pending follow-ups (kind, person_id filters)
GET    /api/suggestions/count             pending follow-ups per kind
POST   /api/suggestions/detect            look for follow-ups now (the worker also does)
POST   /api/suggestions/{id}/accept       create what it proposes (task, person, commitment)
POST   /api/suggestions/{id}/dismiss
POST   /api/suggestions/{id}/snooze       hide until a time (or for N minutes)
GET    /api/briefing                      today's briefing (built if missing or stale)
POST   /api/briefing                      rebuild it now, with the model's summary
"""

import uuid
from datetime import UTC, datetime, timedelta
from typing import Annotated

from fastapi import APIRouter, Depends, Query
from sqlalchemy import select

from app.api.deps import get_app_settings, get_provider
from app.api.entities import SessionDep
from app.core.config import Settings
from app.core.errors import NotFoundError
from app.llm.base import ModelProvider
from app.models import (
    Briefing,
    Commitment,
    Event,
    EventAttendee,
    Interaction,
    InteractionParticipant,
    Person,
)
from app.models.enums import CommitmentStatus, EntityType, EventStatus
from app.schemas.automation import SnoozeRequest
from app.schemas.common import Page
from app.schemas.entities import CommitmentRead, TaskRead, TimeZoneName
from app.schemas.intelligence import (
    BriefingRead,
    DetectSummary,
    PersonInsights,
    PriorityItem,
    PriorityList,
    RelationshipList,
    RelationshipRead,
    SuggestionAccept,
    SuggestionCounts,
    SuggestionFilters,
    SuggestionRead,
    TimelineItem,
)
from app.services import briefing as briefing_service
from app.services import suggestions as suggestion_service
from app.services.priorities import prioritised
from app.services.recurrence import get_zone, occurrences
from app.services.relationships import Health, all_health, health_for

SettingsDep = Annotated[Settings, Depends(get_app_settings)]
ProviderDep = Annotated[ModelProvider, Depends(get_provider)]
Zone = Annotated[TimeZoneName | None, Query(description="IANA zone; default DEFAULT_TIMEZONE")]
# A stored briefing older than this is rebuilt (without a new summary) on GET.
BRIEFING_FRESH = timedelta(minutes=10)

router = APIRouter(tags=["intelligence"])


def now() -> datetime:
    return datetime.now(UTC)


def _zone(settings: Settings, timezone: str | None):
    return get_zone(timezone or settings.default_timezone)


def _health(h: Health) -> RelationshipRead:
    return RelationshipRead.model_validate(h, from_attributes=True)


# --- priorities -------------------------------------------------------------------------


@router.get("/api/priorities", response_model=PriorityList)
async def priorities(
    session: SessionDep,
    settings: SettingsDep,
    timezone: Zone = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 20,
):
    items, total = await prioritised(session, now(), _zone(settings, timezone), limit=limit)
    return PriorityList(
        open_tasks=total,
        items=[
            PriorityItem(task=TaskRead.model_validate(x.task), score=x.score, reasons=x.reasons)
            for x in items
        ],
    )


# --- relationships ----------------------------------------------------------------------


@router.get("/api/relationships", response_model=RelationshipList)
async def relationships(
    session: SessionDep,
    settings: SettingsDep,
    timezone: Zone = None,
    status: Annotated[str | None, Query(pattern="^(ok|due_soon|overdue|unknown)$")] = None,
):
    items = await all_health(session, now(), _zone(settings, timezone))
    counts: dict[str, int] = {}
    for h in items:
        counts[h.status] = counts.get(h.status, 0) + 1
    if status:
        items = [h for h in items if h.status == status]
    return RelationshipList(items=[_health(h) for h in items], counts=counts)


@router.get("/api/people/{person_id}/insights", response_model=PersonInsights)
async def person_insights(
    session: SessionDep, settings: SettingsDep, person_id: uuid.UUID, timezone: Zone = None
):
    person = await session.get(Person, person_id)
    if person is None:
        raise NotFoundError(f"person {person_id} not found")
    at = now()
    tz = _zone(settings, timezone)
    [health] = await health_for(session, [person], at, tz)

    timeline: list[TimelineItem] = []
    interactions = await session.scalars(
        select(Interaction)
        .join(InteractionParticipant, InteractionParticipant.interaction_id == Interaction.id)
        .where(InteractionParticipant.person_id == person_id)
        .order_by(Interaction.occurred_at.desc())
        .limit(30)
    )
    for i in interactions:
        timeline.append(
            TimelineItem(
                kind=i.kind.value,
                at=i.occurred_at,
                title=i.title,
                summary=(i.summary or "")[:300] or None,
                direction=i.direction.value if i.direction else None,
                entity_type=EntityType.interaction,
                entity_id=i.id,
            )
        )
    upcoming: list[TimelineItem] = []
    events = await session.scalars(
        select(Event)
        .join(EventAttendee, EventAttendee.event_id == Event.id)
        .where(EventAttendee.person_id == person_id, Event.status != EventStatus.cancelled)
    )
    window_start = at - timedelta(days=365)
    for e in events:
        for occ in occurrences(
            starts_at=e.starts_at,
            ends_at=e.ends_at,
            timezone=e.timezone,
            rule=e.recurrence_rule,
            window_start=window_start,
            window_end=at + timedelta(days=90),
            limit=400,
        ):
            item = TimelineItem(
                kind="meeting",
                at=occ.starts_at,
                title=e.title,
                summary=e.location,
                direction=None,
                entity_type=EntityType.event,
                entity_id=e.id,
            )
            (upcoming if occ.starts_at >= at else timeline).append(item)
    timeline.sort(key=lambda x: x.at, reverse=True)
    upcoming.sort(key=lambda x: x.at)
    commitments = await session.scalars(
        select(Commitment)
        .where(Commitment.person_id == person_id, Commitment.status == CommitmentStatus.open)
        .order_by(Commitment.due_at.asc().nulls_last(), Commitment.created_at)
        .limit(50)
    )
    suggestions, _ = await suggestion_service.list_pending(
        session, at, person_id=person_id, limit=20
    )
    return PersonInsights(
        relationship=_health(health),
        timeline=timeline[:30],
        upcoming_meetings=upcoming[:5],
        commitments=[CommitmentRead.model_validate(c) for c in commitments],
        suggestions=[SuggestionRead.model_validate(x) for x in suggestions],
    )


# --- suggestions ------------------------------------------------------------------------


@router.get("/api/suggestions", response_model=Page[SuggestionRead])
async def list_suggestions(session: SessionDep, filters: Annotated[SuggestionFilters, Query()]):
    items, total = await suggestion_service.list_pending(
        session,
        now(),
        kind=filters.kind,
        person_id=filters.person_id,
        include_snoozed=filters.include_snoozed,
        limit=filters.limit,
        offset=filters.offset,
    )
    return Page[SuggestionRead](
        items=[SuggestionRead.model_validate(x) for x in items],
        total=total,
        limit=filters.limit,
        offset=filters.offset,
    )


@router.get("/api/suggestions/count", response_model=SuggestionCounts)
async def count_suggestions(session: SessionDep):
    by_kind = await suggestion_service.counts(session, now())
    return SuggestionCounts(total=sum(by_kind.values()), by_kind=by_kind)


@router.post("/api/suggestions/detect", response_model=DetectSummary)
async def detect_suggestions(session: SessionDep, settings: SettingsDep, provider: ProviderDep):
    result = await suggestion_service.detect(session, settings, provider, now())
    await session.commit()
    return DetectSummary(summary=result.summary())


@router.post("/api/suggestions/{suggestion_id}/accept", response_model=SuggestionRead)
async def accept_suggestion(
    session: SessionDep, suggestion_id: uuid.UUID, body: SuggestionAccept | None = None
):
    body = body or SuggestionAccept()
    sug = await suggestion_service.accept(
        session,
        suggestion_id,
        now=now(),
        tz=get_zone(body.timezone),
        title=body.title,
        due_at=body.due_at,
    )
    await session.commit()
    return sug


@router.post("/api/suggestions/{suggestion_id}/dismiss", response_model=SuggestionRead)
async def dismiss_suggestion(session: SessionDep, suggestion_id: uuid.UUID):
    sug = await suggestion_service.dismiss(session, suggestion_id, now=now())
    await session.commit()
    return sug


@router.post("/api/suggestions/{suggestion_id}/snooze", response_model=SuggestionRead)
async def snooze_suggestion(session: SessionDep, suggestion_id: uuid.UUID, body: SnoozeRequest):
    at = now()
    until = body.until or at + timedelta(minutes=body.minutes or 0)
    sug = await suggestion_service.snooze(session, suggestion_id, until=until, now=at)
    await session.commit()
    return sug


# --- briefing ---------------------------------------------------------------------------


@router.get("/api/briefing", response_model=BriefingRead)
async def get_briefing(session: SessionDep, settings: SettingsDep, timezone: Zone = None):
    at = now()
    tz = _zone(settings, timezone)
    day = at.astimezone(tz).date()
    stored = await session.scalar(
        select(Briefing).where(Briefing.day == day, Briefing.timezone == tz.key)
    )
    if stored is not None and at - stored.generated_at < BRIEFING_FRESH:
        return stored
    briefing = await briefing_service.generate(session, settings, None, at, tz, with_summary=False)
    await session.commit()
    return briefing


@router.post("/api/briefing", response_model=BriefingRead)
async def refresh_briefing(
    session: SessionDep,
    settings: SettingsDep,
    provider: ProviderDep,
    timezone: Zone = None,
    summary: bool = True,
):
    briefing = await briefing_service.generate(
        session, settings, provider, now(), _zone(settings, timezone), with_summary=summary
    )
    await session.commit()
    return briefing
