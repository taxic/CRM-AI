"""Core entities: people, projects, tasks, events, commitments and interactions.

Tasks and events are deliberately separate:
* a task is work to be done; it may have a due time but does not occupy time;
* an event is a block of time on the calendar, with a start and an end.
A task can be linked to the event where it will be worked on (see EntityLink).

Events keep their instants in UTC plus the IANA time zone they were scheduled
in, and may repeat (see app.services.recurrence).
"""

import uuid
from datetime import date, datetime

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    Uuid,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base
from app.models.common import IdMixin, ProvenanceMixin, TimestampMixin, enum_column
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


def _project_fk() -> Mapped[uuid.UUID | None]:
    return mapped_column(Uuid, ForeignKey("projects.id", ondelete="SET NULL"), index=True)


class Person(IdMixin, TimestampMixin, ProvenanceMixin, Base):
    __tablename__ = "people"

    name: Mapped[str] = mapped_column(String(200))
    email: Mapped[str | None] = mapped_column(String(320))
    phone: Mapped[str | None] = mapped_column(String(50))
    organization: Mapped[str | None] = mapped_column(String(200))
    job_title: Mapped[str | None] = mapped_column(String(200))
    notes: Mapped[str | None] = mapped_column(Text)
    # Keep in touch at least every N days (Phase 8). Null: inferred from history.
    contact_every_days: Mapped[int | None] = mapped_column(Integer)
    status: Mapped[PersonStatus] = mapped_column(
        enum_column(PersonStatus, "status"),
        default=PersonStatus.active,
        server_default=PersonStatus.active.value,
        index=True,
    )


class Project(IdMixin, TimestampMixin, ProvenanceMixin, Base):
    __tablename__ = "projects"

    name: Mapped[str] = mapped_column(String(200))
    description: Mapped[str | None] = mapped_column(Text)
    status: Mapped[ProjectStatus] = mapped_column(
        enum_column(ProjectStatus, "status"),
        default=ProjectStatus.active,
        server_default=ProjectStatus.active.value,
        index=True,
    )
    start_date: Mapped[date | None] = mapped_column(Date)
    target_date: Mapped[date | None] = mapped_column(Date)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class Task(IdMixin, TimestampMixin, ProvenanceMixin, Base):
    __tablename__ = "tasks"

    title: Mapped[str] = mapped_column(String(500))
    description: Mapped[str | None] = mapped_column(Text)
    status: Mapped[TaskStatus] = mapped_column(
        enum_column(TaskStatus, "status"),
        default=TaskStatus.todo,
        server_default=TaskStatus.todo.value,
        index=True,
    )
    priority: Mapped[Priority] = mapped_column(
        enum_column(Priority, "priority"),
        default=Priority.normal,
        server_default=Priority.normal.value,
    )
    due_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), index=True)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    project_id: Mapped[uuid.UUID | None] = _project_fk()


class Event(IdMixin, TimestampMixin, ProvenanceMixin, Base):
    __tablename__ = "events"
    __table_args__ = (
        CheckConstraint("ends_at IS NULL OR ends_at >= starts_at", name="ends_after_start"),
    )

    title: Mapped[str] = mapped_column(String(500))
    description: Mapped[str | None] = mapped_column(Text)
    location: Mapped[str | None] = mapped_column(String(500))
    starts_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    ends_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    all_day: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    # IANA zone the event was scheduled in. Repeats are expanded on its wall
    # clock, and all-day events cover whole days in it.
    timezone: Mapped[str] = mapped_column(String(64), default="UTC", server_default="UTC")
    # RFC 5545 RRULE without DTSTART (e.g. "FREQ=WEEKLY;BYDAY=MO"); null = one-off.
    recurrence_rule: Mapped[str | None] = mapped_column(String(500))
    status: Mapped[EventStatus] = mapped_column(
        enum_column(EventStatus, "status"),
        default=EventStatus.confirmed,
        server_default=EventStatus.confirmed.value,
    )
    project_id: Mapped[uuid.UUID | None] = _project_fk()

    attendees: Mapped[list["EventAttendee"]] = relationship(
        cascade="all, delete-orphan", lazy="selectin", order_by="EventAttendee.person_id"
    )


class EventAttendee(Base):
    __tablename__ = "event_attendees"

    event_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("events.id", ondelete="CASCADE"), primary_key=True
    )
    person_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("people.id", ondelete="CASCADE"), primary_key=True, index=True
    )
    response: Mapped[AttendeeResponse] = mapped_column(
        enum_column(AttendeeResponse, "response"),
        default=AttendeeResponse.needs_action,
        server_default=AttendeeResponse.needs_action.value,
    )


class Commitment(IdMixin, TimestampMixin, ProvenanceMixin, Base):
    """A promise: something the user owes someone, or someone owes the user."""

    __tablename__ = "commitments"

    title: Mapped[str] = mapped_column(String(500))
    description: Mapped[str | None] = mapped_column(Text)
    direction: Mapped[CommitmentDirection] = mapped_column(
        enum_column(CommitmentDirection, "direction")
    )
    # The other party: who the user promised, or who promised the user.
    person_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("people.id", ondelete="SET NULL"), index=True
    )
    status: Mapped[CommitmentStatus] = mapped_column(
        enum_column(CommitmentStatus, "status"),
        default=CommitmentStatus.open,
        server_default=CommitmentStatus.open.value,
        index=True,
    )
    due_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), index=True)
    fulfilled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    project_id: Mapped[uuid.UUID | None] = _project_fk()


class Interaction(IdMixin, TimestampMixin, ProvenanceMixin, Base):
    """Something that happened between the user and other people."""

    __tablename__ = "interactions"

    kind: Mapped[InteractionKind] = mapped_column(enum_column(InteractionKind, "kind"))
    direction: Mapped[InteractionDirection | None] = mapped_column(
        enum_column(InteractionDirection, "direction")
    )
    occurred_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    title: Mapped[str | None] = mapped_column(String(500))
    summary: Mapped[str | None] = mapped_column(Text)

    participants: Mapped[list["InteractionParticipant"]] = relationship(
        cascade="all, delete-orphan", lazy="selectin", order_by="InteractionParticipant.person_id"
    )


class InteractionParticipant(Base):
    __tablename__ = "interaction_participants"

    interaction_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("interactions.id", ondelete="CASCADE"), primary_key=True
    )
    person_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("people.id", ondelete="CASCADE"), primary_key=True, index=True
    )
    role: Mapped[ParticipantRole] = mapped_column(
        enum_column(ParticipantRole, "role"),
        default=ParticipantRole.participant,
        server_default=ParticipantRole.participant.value,
    )


# Case-insensitive lookups by email (e.g. matching an incoming message sender).
Index("ix_people_email_lower", func.lower(Person.email))
