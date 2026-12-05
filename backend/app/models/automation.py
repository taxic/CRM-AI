"""Automation (Phase 6): reminders, the inbox, scheduled automations, approvals
and the background worker's run history.

* `Reminder` is something to tell the user at a time. Automatic ones are
  planned by the worker from task due times and event starts; custom ones are
  added by the user or the assistant.
* `Notification` is an item in the in-app inbox: a reminder that fired, the
  result of an automation, or an action waiting for approval.
* `Automation` is a user-defined scheduled rule: post a message, or run an
  assistant prompt, at a time of day or every N minutes.
* `Approval` is an assistant write held until the user approves or rejects it.
* `JobRun` is one execution of a background job (with its attempt number),
  and `WorkerHeartbeat` shows whether the worker is alive.
"""

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import (
    Boolean,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    Uuid,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base
from app.models.common import IdMixin, TimestampMixin, enum_column, utcnow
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

ALL_WEEKDAYS = [0, 1, 2, 3, 4, 5, 6]  # Monday = 0, like Python's date.weekday()


def _fk(table: str) -> Mapped[uuid.UUID | None]:
    return mapped_column(Uuid, ForeignKey(f"{table}.id", ondelete="SET NULL"), index=True)


class Reminder(IdMixin, TimestampMixin, Base):
    __tablename__ = "reminders"
    __table_args__ = (
        # One automatic reminder per record and occurrence. A cancelled one
        # stays, so the planner does not bring it back.
        Index(
            "uq_reminders_auto_occurrence",
            "entity_type",
            "entity_id",
            "occurrence_at",
            unique=True,
            postgresql_where=text("source = 'auto'"),
        ),
        Index(None, "status", "remind_at"),
        Index(None, "entity_type", "entity_id"),
    )

    title: Mapped[str] = mapped_column(String(500))
    note: Mapped[str | None] = mapped_column(Text)
    remind_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    # The task or event this is about, if any.
    entity_type: Mapped[EntityType | None] = mapped_column(enum_column(EntityType, "entity_type"))
    entity_id: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    source: Mapped[ReminderSource] = mapped_column(
        enum_column(ReminderSource, "source"), default=ReminderSource.custom
    )
    # Automatic reminders: the due time / occurrence start they announce.
    occurrence_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    status: Mapped[ReminderStatus] = mapped_column(
        enum_column(ReminderStatus, "status"),
        default=ReminderStatus.scheduled,
        server_default=ReminderStatus.scheduled.value,
    )
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    origin: Mapped[Actor] = mapped_column(
        enum_column(Actor, "origin"), default=Actor.user, server_default=Actor.user.value
    )


class Automation(IdMixin, TimestampMixin, Base):
    __tablename__ = "automations"

    name: Mapped[str] = mapped_column(String(200))
    enabled: Mapped[bool] = mapped_column(Boolean, default=True, server_default="true")
    schedule: Mapped[ScheduleKind] = mapped_column(enum_column(ScheduleKind, "schedule"))
    # daily: "HH:MM" local time, on these weekdays (Monday = 0).
    time_of_day: Mapped[str | None] = mapped_column(String(5))
    weekdays: Mapped[list[int]] = mapped_column(
        JSONB, default=lambda: list(ALL_WEEKDAYS), server_default="[0, 1, 2, 3, 4, 5, 6]"
    )
    # interval: every N minutes.
    interval_minutes: Mapped[int | None] = mapped_column(Integer)
    timezone: Mapped[str] = mapped_column(String(64), default="UTC", server_default="UTC")
    action: Mapped[AutomationAction] = mapped_column(enum_column(AutomationAction, "action"))
    # notify: the message. assistant: the prompt.
    message: Mapped[str] = mapped_column(Text)
    next_run_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), index=True)
    last_run_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_status: Mapped[JobStatus | None] = mapped_column(enum_column(JobStatus, "last_status"))
    last_error: Mapped[str | None] = mapped_column(Text)
    # Failed attempts of the current run; reset when a run succeeds or gives up.
    retry_count: Mapped[int] = mapped_column(Integer, default=0, server_default="0")


class Approval(IdMixin, TimestampMixin, Base):
    __tablename__ = "approvals"

    tool: Mapped[str] = mapped_column(String(100))
    arguments: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict, server_default="{}")
    # What will happen, in words ("Create task 'Call Ana'").
    summary: Mapped[str] = mapped_column(Text)
    status: Mapped[ApprovalStatus] = mapped_column(
        enum_column(ApprovalStatus, "status"),
        default=ApprovalStatus.pending,
        server_default=ApprovalStatus.pending.value,
        index=True,
    )
    # Time zone the arguments were written in ("Friday 5pm").
    timezone: Mapped[str] = mapped_column(String(64), default="UTC", server_default="UTC")
    automation_id: Mapped[uuid.UUID | None] = _fk("automations")
    conversation_id: Mapped[uuid.UUID | None] = _fk("assistant_conversations")
    # The assistant run that proposed it; resumed once all its approvals are decided.
    run_id: Mapped[uuid.UUID | None] = _fk("agent_runs")
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    result_summary: Mapped[str | None] = mapped_column(Text)
    error: Mapped[str | None] = mapped_column(Text)
    entity_type: Mapped[EntityType | None] = mapped_column(enum_column(EntityType, "entity_type"))
    entity_id: Mapped[uuid.UUID | None] = mapped_column(Uuid)


class Notification(IdMixin, Base):
    __tablename__ = "notifications"
    __table_args__ = (Index(None, "status", "created_at"),)

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, server_default=func.now()
    )
    kind: Mapped[NotificationKind] = mapped_column(enum_column(NotificationKind, "kind"))
    title: Mapped[str] = mapped_column(String(500))
    body: Mapped[str | None] = mapped_column(Text)
    status: Mapped[NotificationStatus] = mapped_column(
        enum_column(NotificationStatus, "status"),
        default=NotificationStatus.unread,
        server_default=NotificationStatus.unread.value,
    )
    read_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Hidden from the inbox until then, and unread again afterwards.
    snoozed_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    entity_type: Mapped[EntityType | None] = mapped_column(enum_column(EntityType, "entity_type"))
    entity_id: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    reminder_id: Mapped[uuid.UUID | None] = _fk("reminders")
    automation_id: Mapped[uuid.UUID | None] = _fk("automations")
    approval_id: Mapped[uuid.UUID | None] = _fk("approvals")
    conversation_id: Mapped[uuid.UUID | None] = _fk("assistant_conversations")


class JobRun(IdMixin, Base):
    __tablename__ = "job_runs"

    job: Mapped[str] = mapped_column(String(100), index=True)
    automation_id: Mapped[uuid.UUID | None] = _fk("automations")
    integration_id: Mapped[uuid.UUID | None] = _fk("integrations")
    started_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, server_default=func.now(), index=True
    )
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    status: Mapped[JobStatus] = mapped_column(enum_column(JobStatus, "status"))
    attempt: Mapped[int] = mapped_column(Integer, default=1, server_default="1")
    summary: Mapped[str | None] = mapped_column(Text)
    error: Mapped[str | None] = mapped_column(Text)


class WorkerHeartbeat(Base):
    __tablename__ = "worker_heartbeats"

    name: Mapped[str] = mapped_column(String(50), primary_key=True)
    host: Mapped[str] = mapped_column(String(200))
    version: Mapped[str] = mapped_column(String(50))
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    last_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
