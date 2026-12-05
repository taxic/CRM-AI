"""API models for Phase 8: priorities, relationships, suggestions and briefings."""

import uuid
from datetime import date, datetime
from typing import Any, Literal

from pydantic import AwareDatetime, BaseModel, Field

from app.models.enums import EntityType, SuggestionKind, SuggestionStatus
from app.schemas.common import InputModel, ReadModel
from app.schemas.entities import CommitmentRead, TaskRead, TimeZoneName


class PriorityItem(BaseModel):
    task: TaskRead
    score: int
    reasons: list[str]


class PriorityList(BaseModel):
    open_tasks: int
    items: list[PriorityItem]


HealthStatus = Literal["ok", "due_soon", "overdue", "unknown"]


class RelationshipRead(BaseModel):
    person_id: uuid.UUID
    name: str
    status: HealthStatus
    last_contact_at: datetime | None
    last_contact_title: str | None
    days_since: int | None
    contacts_90d: int
    cadence_days: int | None
    cadence_source: Literal["set", "inferred"] | None
    due_in_days: int | None = Field(description="Days left before overdue; negative when overdue")
    next_meeting_at: datetime | None
    owed_by_me: int
    owed_to_me: int
    reasons: list[str]


class RelationshipList(BaseModel):
    items: list[RelationshipRead]
    counts: dict[str, int]


class TimelineItem(BaseModel):
    kind: str  # interaction kind, or "meeting"
    at: datetime
    title: str | None
    summary: str | None
    direction: str | None
    entity_type: EntityType
    entity_id: uuid.UUID


class SuggestionRead(ReadModel):
    id: uuid.UUID
    kind: SuggestionKind
    status: SuggestionStatus
    title: str
    reason: str | None
    person_id: uuid.UUID | None
    source_id: uuid.UUID | None
    proposal: dict[str, Any]
    occurred_at: datetime | None
    snoozed_until: datetime | None
    resolved_at: datetime | None
    entity_type: EntityType | None
    entity_id: uuid.UUID | None
    created_at: datetime


class PersonInsights(BaseModel):
    relationship: RelationshipRead
    timeline: list[TimelineItem]
    upcoming_meetings: list[TimelineItem]
    commitments: list[CommitmentRead]
    suggestions: list[SuggestionRead]


class SuggestionFilters(InputModel):
    kind: SuggestionKind | None = None
    person_id: uuid.UUID | None = None
    include_snoozed: bool = False
    limit: int = Field(default=50, ge=1, le=200)
    offset: int = Field(default=0, ge=0)


class SuggestionAccept(InputModel):
    title: str | None = Field(default=None, min_length=1, max_length=500)
    due_at: AwareDatetime | None = None
    timezone: TimeZoneName = "UTC"


class SuggestionCounts(BaseModel):
    total: int
    by_kind: dict[str, int]


class DetectSummary(BaseModel):
    summary: str | None


class BriefingRead(ReadModel):
    id: uuid.UUID
    day: date
    timezone: str
    content: dict[str, Any]
    summary: str | None
    summary_error: str | None
    model: str | None
    generated_at: datetime
