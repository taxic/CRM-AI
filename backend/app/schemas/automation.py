"""Schemas for reminders, the inbox, automations, approvals and the worker."""

import uuid
from datetime import datetime
from typing import Annotated, Any, Literal

from pydantic import AfterValidator, AwareDatetime, Field, field_validator, model_validator

from app.models.enums import (
    Actor,
    ApprovalStatus,
    AutomationAction,
    EntityType,
    JobStatus,
    NotificationKind,
    NotificationStatus,
    ReminderSource,
    ReminderStatus,
    ScheduleKind,
)
from app.schemas.common import InputModel, ListFilters, LongText, Name, ReadModel, Title
from app.schemas.entities import TimeZoneName
from app.services.schedule import describe, parse_time_of_day

# Reminders can be about these records.
RemindableType = Literal["task", "event", "commitment"]


def _time_of_day(value: str) -> str:
    return parse_time_of_day(value).strftime("%H:%M")


TimeOfDay = Annotated[str, AfterValidator(_time_of_day), Field(examples=["08:00"])]
Weekdays = Annotated[
    list[Annotated[int, Field(ge=0, le=6)]],
    Field(description="0 = Monday ... 6 = Sunday", min_length=1, max_length=7),
]


# --- reminders --------------------------------------------------------------


class ReminderCreate(InputModel):
    remind_at: AwareDatetime
    # Defaults to the task's or event's title when the reminder is about one.
    title: Title | None = None
    note: LongText | None = None
    entity_type: RemindableType | None = None
    entity_id: uuid.UUID | None = None

    @model_validator(mode="after")
    def _check(self):
        if (self.entity_type is None) != (self.entity_id is None):
            raise ValueError("entity_type and entity_id go together")
        if self.title is None and self.entity_id is None:
            raise ValueError("title is required for a reminder that is not about a record")
        return self


class ReminderUpdate(InputModel):
    remind_at: AwareDatetime | None = None
    title: Title | None = None
    note: LongText | None = None
    # Cancel a reminder, or schedule a cancelled one again.
    status: Literal["scheduled", "cancelled"] | None = None


class ReminderRead(ReadModel):
    id: uuid.UUID
    created_at: datetime
    updated_at: datetime
    title: str
    note: str | None
    remind_at: datetime
    entity_type: EntityType | None
    entity_id: uuid.UUID | None
    source: ReminderSource
    occurrence_at: datetime | None
    status: ReminderStatus
    sent_at: datetime | None
    origin: Actor


class ReminderFilters(ListFilters):
    status: ReminderStatus | None = None
    source: ReminderSource | None = None
    entity_type: EntityType | None = None
    entity_id: uuid.UUID | None = None
    after: AwareDatetime | None = Field(default=None, description="remind_at at or after")
    before: AwareDatetime | None = Field(default=None, description="remind_at before")


# --- notifications ----------------------------------------------------------


class NotificationRead(ReadModel):
    id: uuid.UUID
    created_at: datetime
    kind: NotificationKind
    title: str
    body: str | None
    status: NotificationStatus
    read_at: datetime | None
    snoozed_until: datetime | None
    entity_type: EntityType | None
    entity_id: uuid.UUID | None
    reminder_id: uuid.UUID | None
    automation_id: uuid.UUID | None
    approval_id: uuid.UUID | None
    conversation_id: uuid.UUID | None


class NotificationFilters(InputModel):
    view: Literal["active", "unread", "snoozed", "dismissed", "all"] = "active"
    kind: NotificationKind | None = None
    limit: int = Field(default=50, ge=1, le=200)
    offset: int = Field(default=0, ge=0)


class NotificationCount(ReadModel):
    unread: int
    pending_approvals: int


class SnoozeRequest(InputModel):
    until: AwareDatetime | None = None
    minutes: int | None = Field(default=None, ge=1, le=60 * 24 * 30)

    @model_validator(mode="after")
    def _one(self):
        if (self.until is None) == (self.minutes is None):
            raise ValueError("give either until or minutes")
        return self


class MarkAllResult(ReadModel):
    updated: int


# --- automations --------------------------------------------------------------


class AutomationBase(InputModel):
    @field_validator("message", check_fields=False)
    @classmethod
    def _message(cls, v: str | None) -> str | None:
        if v is not None and not v.strip():
            raise ValueError("message cannot be empty")
        return v.strip() if v is not None else v


class AutomationCreate(AutomationBase):
    name: Name
    enabled: bool = True
    schedule: ScheduleKind
    time_of_day: TimeOfDay | None = None
    weekdays: Weekdays = Field(default_factory=lambda: [0, 1, 2, 3, 4, 5, 6])
    interval_minutes: int | None = Field(default=None, ge=5, le=60 * 24 * 7)
    timezone: TimeZoneName = "UTC"
    action: AutomationAction
    message: Annotated[str, Field(min_length=1, max_length=10_000)]

    @model_validator(mode="after")
    def _schedule(self):
        check_schedule(self.schedule, self.time_of_day, self.interval_minutes)
        return self


class AutomationUpdate(AutomationBase):
    name: Name | None = None
    enabled: bool | None = None
    schedule: ScheduleKind | None = None
    time_of_day: TimeOfDay | None = None
    weekdays: Weekdays | None = None
    interval_minutes: int | None = Field(default=None, ge=5, le=60 * 24 * 7)
    timezone: TimeZoneName | None = None
    action: AutomationAction | None = None
    message: Annotated[str, Field(min_length=1, max_length=10_000)] | None = None

    @model_validator(mode="after")
    def _no_nulls(self):
        for name in self.model_fields_set & {
            "name",
            "enabled",
            "schedule",
            "weekdays",
            "timezone",
            "action",
            "message",
        }:
            if getattr(self, name) is None:
                raise ValueError(f"'{name}' cannot be null")
        return self


def check_schedule(schedule: ScheduleKind, time_of_day: str | None, interval: int | None) -> None:
    if schedule == ScheduleKind.daily and not time_of_day:
        raise ValueError("time_of_day is required for a daily schedule")
    if schedule == ScheduleKind.interval and not interval:
        raise ValueError("interval_minutes is required for an interval schedule")


class AutomationRead(ReadModel):
    id: uuid.UUID
    created_at: datetime
    updated_at: datetime
    name: str
    enabled: bool
    schedule: ScheduleKind
    time_of_day: str | None
    weekdays: list[int]
    interval_minutes: int | None
    timezone: str
    action: AutomationAction
    message: str
    next_run_at: datetime | None
    last_run_at: datetime | None
    last_status: JobStatus | None
    last_error: str | None
    retry_count: int
    schedule_text: str = ""

    @model_validator(mode="after")
    def _describe(self):
        self.schedule_text = describe(
            schedule=self.schedule,
            time_of_day=self.time_of_day,
            weekdays=self.weekdays,
            interval_minutes=self.interval_minutes,
        )
        return self


class AutomationFilters(ListFilters):
    enabled: bool | None = None


# --- approvals ------------------------------------------------------------------


class ApprovalRead(ReadModel):
    id: uuid.UUID
    created_at: datetime
    updated_at: datetime
    tool: str
    arguments: dict[str, Any]
    summary: str
    status: ApprovalStatus
    timezone: str
    automation_id: uuid.UUID | None
    conversation_id: uuid.UUID | None
    decided_at: datetime | None
    result_summary: str | None
    error: str | None
    entity_type: EntityType | None
    entity_id: uuid.UUID | None


class ApprovalFilters(InputModel):
    status: ApprovalStatus | Literal["all"] = ApprovalStatus.pending
    limit: int = Field(default=50, ge=1, le=200)
    offset: int = Field(default=0, ge=0)


# --- worker ---------------------------------------------------------------------


class JobRunRead(ReadModel):
    id: uuid.UUID
    job: str
    automation_id: uuid.UUID | None
    integration_id: uuid.UUID | None = None
    started_at: datetime
    finished_at: datetime | None
    status: JobStatus
    attempt: int
    summary: str | None
    error: str | None


class JobRunFilters(InputModel):
    job: str | None = Field(default=None, max_length=100)
    automation_id: uuid.UUID | None = None
    status: JobStatus | None = None
    limit: int = Field(default=50, ge=1, le=200)
    offset: int = Field(default=0, ge=0)


class WorkerStatus(ReadModel):
    # ok: seen recently. stale: seen, but not lately (stopped or stuck).
    # not_running: never seen. unknown: the database could not be read.
    status: Literal["ok", "stale", "not_running", "unknown"]
    host: str | None = None
    version: str | None = None
    started_at: datetime | None = None
    last_seen_at: datetime | None = None
    in_api: bool = False
    tick_seconds: int
    jobs: list[str] = []
    detail: str | None = None
