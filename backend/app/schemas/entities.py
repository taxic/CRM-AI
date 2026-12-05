"""Request and response schemas for the core entities.

All timestamps must include a timezone (e.g. `2026-12-01T09:00:00Z`), so a
due time can never be silently interpreted in the wrong zone.
"""

import uuid
from datetime import date, datetime
from typing import Annotated

from pydantic import (
    AfterValidator,
    AwareDatetime,
    EmailStr,
    Field,
    StringConstraints,
    model_validator,
)

from app.models.enums import (
    AttendeeResponse,
    CommitmentDirection,
    CommitmentStatus,
    EventStatus,
    InteractionDirection,
    InteractionKind,
    ParticipantRole,
    PersonStatus,
    Priority,
    ProjectStatus,
    TaskStatus,
)
from app.schemas.common import (
    InputModel,
    ListFilters,
    LongText,
    Name,
    ReadModel,
    RecordRead,
    Title,
    UpdateModel,
    text_field,
)
from app.services.recurrence import normalize_rule, validate_timezone

TimeZoneName = Annotated[
    str,
    AfterValidator(validate_timezone),
    Field(description="IANA time zone, e.g. 'Europe/London'", examples=["Europe/London"]),
]
RecurrenceRule = Annotated[
    str,
    AfterValidator(normalize_rule),
    Field(
        description="RFC 5545 RRULE without DTSTART, e.g. 'FREQ=WEEKLY;BYDAY=MO'. "
        "UNTIL is a local date/time in the event's time zone.",
        examples=["FREQ=WEEKLY;BYDAY=MO,WE"],
    ),
]
Phone = Annotated[str, StringConstraints(strip_whitespace=True, max_length=50)]
ShortText = text_field(200)


class ProvenanceInput(InputModel):
    source_id: uuid.UUID | None = Field(
        default=None, description="The source this information came from, if any"
    )


# --- People ---------------------------------------------------------------


# Keep in touch at least every N days (relationship intelligence, Phase 8).
ContactEvery = Annotated[
    int, Field(ge=1, le=3650, description="Keep in touch at least every N days")
]


class PersonCreate(ProvenanceInput):
    name: Name
    email: EmailStr | None = None
    phone: Phone | None = None
    organization: ShortText | None = None
    job_title: ShortText | None = None
    notes: LongText | None = None
    contact_every_days: ContactEvery | None = None
    status: PersonStatus = PersonStatus.active


class PersonUpdate(UpdateModel):
    required_fields = frozenset({"name", "status"})
    name: Name | None = None
    email: EmailStr | None = None
    phone: Phone | None = None
    organization: ShortText | None = None
    job_title: ShortText | None = None
    notes: LongText | None = None
    contact_every_days: ContactEvery | None = None
    status: PersonStatus | None = None


class PersonRead(RecordRead):
    name: str
    email: str | None
    phone: str | None
    organization: str | None
    job_title: str | None
    notes: str | None
    contact_every_days: int | None
    status: PersonStatus


class PersonFilters(ListFilters):
    status: PersonStatus | None = None


# --- Projects -------------------------------------------------------------


class ProjectCreate(ProvenanceInput):
    name: Name
    description: LongText | None = None
    status: ProjectStatus = ProjectStatus.active
    start_date: date | None = None
    target_date: date | None = None


class ProjectUpdate(UpdateModel):
    required_fields = frozenset({"name", "status"})
    name: Name | None = None
    description: LongText | None = None
    status: ProjectStatus | None = None
    start_date: date | None = None
    target_date: date | None = None


class ProjectRead(RecordRead):
    name: str
    description: str | None
    status: ProjectStatus
    start_date: date | None
    target_date: date | None
    completed_at: datetime | None


class ProjectFilters(ListFilters):
    status: ProjectStatus | None = None


# --- Tasks ----------------------------------------------------------------


class TaskCreate(ProvenanceInput):
    title: Title
    description: LongText | None = None
    status: TaskStatus = TaskStatus.todo
    priority: Priority = Priority.normal
    due_at: AwareDatetime | None = None
    project_id: uuid.UUID | None = None


class TaskUpdate(UpdateModel):
    required_fields = frozenset({"title", "status", "priority"})
    title: Title | None = None
    description: LongText | None = None
    status: TaskStatus | None = None
    priority: Priority | None = None
    due_at: AwareDatetime | None = None
    project_id: uuid.UUID | None = None


class TaskRead(RecordRead):
    title: str
    description: str | None
    status: TaskStatus
    priority: Priority
    due_at: datetime | None
    completed_at: datetime | None
    project_id: uuid.UUID | None


class TaskFilters(ListFilters):
    status: list[TaskStatus] | None = Field(default=None, description="Repeat to match several")
    priority: Priority | None = None
    project_id: uuid.UUID | None = None
    due_before: AwareDatetime | None = None
    due_after: AwareDatetime | None = None


# --- Events ---------------------------------------------------------------


class AttendeeInput(InputModel):
    person_id: uuid.UUID
    response: AttendeeResponse = AttendeeResponse.needs_action


class AttendeeRead(ReadModel):
    person_id: uuid.UUID
    response: AttendeeResponse


class EventCreate(ProvenanceInput):
    title: Title
    description: LongText | None = None
    location: text_field(500) | None = None
    starts_at: AwareDatetime
    ends_at: AwareDatetime | None = None
    all_day: bool = Field(
        default=False,
        description="Whole days in the event's time zone; ends_at is exclusive (next midnight)",
    )
    timezone: TimeZoneName = "UTC"
    recurrence_rule: RecurrenceRule | None = None
    status: EventStatus = EventStatus.confirmed
    project_id: uuid.UUID | None = None
    attendees: list[AttendeeInput] = Field(default_factory=list, max_length=500)

    @model_validator(mode="after")
    def _ends_after_start(self):
        if self.ends_at is not None and self.ends_at < self.starts_at:
            raise ValueError("ends_at must not be before starts_at")
        return self


class EventUpdate(UpdateModel):
    required_fields = frozenset(
        {"title", "starts_at", "all_day", "timezone", "status", "attendees"}
    )
    title: Title | None = None
    description: LongText | None = None
    location: text_field(500) | None = None
    starts_at: AwareDatetime | None = None
    ends_at: AwareDatetime | None = None
    all_day: bool | None = None
    timezone: TimeZoneName | None = None
    recurrence_rule: RecurrenceRule | None = None
    status: EventStatus | None = None
    project_id: uuid.UUID | None = None
    attendees: list[AttendeeInput] | None = Field(
        default=None, max_length=500, description="Replaces the whole attendee list"
    )


class EventRead(RecordRead):
    title: str
    description: str | None
    location: str | None
    starts_at: datetime
    ends_at: datetime | None
    all_day: bool
    timezone: str
    recurrence_rule: str | None
    status: EventStatus
    project_id: uuid.UUID | None
    attendees: list[AttendeeRead]


class EventFilters(ListFilters):
    status: EventStatus | None = None
    project_id: uuid.UUID | None = None
    person_id: uuid.UUID | None = Field(default=None, description="Events this person attends")
    window_start: AwareDatetime | None = Field(
        default=None,
        description="Only events that end at or after this time. Repeating series are "
        "listed if they start before window_end; use /api/calendar for occurrences.",
    )
    window_end: AwareDatetime | None = Field(
        default=None, description="Only events that start before this time"
    )


# --- Commitments ----------------------------------------------------------


class CommitmentCreate(ProvenanceInput):
    title: Title
    description: LongText | None = None
    direction: CommitmentDirection
    person_id: uuid.UUID | None = None
    status: CommitmentStatus = CommitmentStatus.open
    due_at: AwareDatetime | None = None
    project_id: uuid.UUID | None = None


class CommitmentUpdate(UpdateModel):
    required_fields = frozenset({"title", "direction", "status"})
    title: Title | None = None
    description: LongText | None = None
    direction: CommitmentDirection | None = None
    person_id: uuid.UUID | None = None
    status: CommitmentStatus | None = None
    due_at: AwareDatetime | None = None
    project_id: uuid.UUID | None = None


class CommitmentRead(RecordRead):
    title: str
    description: str | None
    direction: CommitmentDirection
    person_id: uuid.UUID | None
    status: CommitmentStatus
    due_at: datetime | None
    fulfilled_at: datetime | None
    project_id: uuid.UUID | None


class CommitmentFilters(ListFilters):
    status: CommitmentStatus | None = None
    direction: CommitmentDirection | None = None
    person_id: uuid.UUID | None = None
    project_id: uuid.UUID | None = None
    due_before: AwareDatetime | None = None


# --- Interactions ---------------------------------------------------------


class ParticipantInput(InputModel):
    person_id: uuid.UUID
    role: ParticipantRole = ParticipantRole.participant


class ParticipantRead(ReadModel):
    person_id: uuid.UUID
    role: ParticipantRole


class InteractionCreate(ProvenanceInput):
    kind: InteractionKind
    direction: InteractionDirection | None = None
    occurred_at: AwareDatetime
    title: Title | None = None
    summary: LongText | None = None
    participants: list[ParticipantInput] = Field(default_factory=list, max_length=500)


class InteractionUpdate(UpdateModel):
    required_fields = frozenset({"kind", "occurred_at", "participants"})
    kind: InteractionKind | None = None
    direction: InteractionDirection | None = None
    occurred_at: AwareDatetime | None = None
    title: Title | None = None
    summary: LongText | None = None
    participants: list[ParticipantInput] | None = Field(
        default=None, max_length=500, description="Replaces the whole participant list"
    )


class InteractionRead(RecordRead):
    kind: InteractionKind
    direction: InteractionDirection | None
    occurred_at: datetime
    title: str | None
    summary: str | None
    participants: list[ParticipantRead]


class InteractionFilters(ListFilters):
    kind: InteractionKind | None = None
    person_id: uuid.UUID | None = Field(default=None, description="Interactions with this person")
    occurred_after: AwareDatetime | None = None
    occurred_before: AwareDatetime | None = None
