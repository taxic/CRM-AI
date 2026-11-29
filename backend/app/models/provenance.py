"""Provenance, relationships and audit: sources, entity links and the activity log."""

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    Index,
    String,
    Text,
    UniqueConstraint,
    Uuid,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base
from app.models.common import IdMixin, ProvenanceMixin, TimestampMixin, enum_column, utcnow
from app.models.enums import ActivityAction, Actor, EntityType, SourceKind


class Source(IdMixin, Base):
    """Where a piece of information came from: an email, a calendar entry, a note...

    Records created by hand have no source. Records extracted or imported from
    somewhere point at a Source, so every fact can be traced back. Sources are
    append-only: they are never edited, so provenance cannot be rewritten.
    """

    __tablename__ = "sources"
    __table_args__ = (
        # Re-importing the same external item reuses its source instead of duplicating it.
        UniqueConstraint("kind", "external_id"),
    )

    kind: Mapped[SourceKind] = mapped_column(enum_column(SourceKind, "kind"))
    # Identifier in the originating system (message id, calendar uid...).
    external_id: Mapped[str | None] = mapped_column(String(500))
    uri: Mapped[str | None] = mapped_column(Text)
    title: Mapped[str | None] = mapped_column(String(500))
    # The exact text the information was taken from, when there is one.
    excerpt: Mapped[str | None] = mapped_column(Text)
    # When the original item was created or observed (e.g. the email's date).
    captured_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, server_default=func.now()
    )
    meta: Mapped[dict[str, Any]] = mapped_column(
        "metadata", JSONB, default=dict, server_default="{}"
    )
    origin: Mapped[Actor] = mapped_column(
        enum_column(Actor, "origin"), default=Actor.user, server_default=Actor.user.value
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, server_default=func.now()
    )


class EntityLink(IdMixin, TimestampMixin, ProvenanceMixin, Base):
    """A typed, directed relationship between any two core entities.

    Structural relationships that every record of a type has (a task's
    project, an event's attendees) are real foreign keys. Everything else is a
    link: "this task came from that email", "Ana reports to Ben", "this
    commitment is about that meeting". Link endpoints are validated by the
    service layer, and links are removed when either endpoint is deleted.
    """

    __tablename__ = "entity_links"
    __table_args__ = (
        UniqueConstraint("from_type", "from_id", "to_type", "to_id", "relation"),
        CheckConstraint("NOT (from_type = to_type AND from_id = to_id)", name="no_self_link"),
        Index(None, "from_type", "from_id"),
        Index(None, "to_type", "to_id"),
    )

    from_type: Mapped[EntityType] = mapped_column(enum_column(EntityType, "from_type"))
    from_id: Mapped[uuid.UUID] = mapped_column(Uuid)
    to_type: Mapped[EntityType] = mapped_column(enum_column(EntityType, "to_type"))
    to_id: Mapped[uuid.UUID] = mapped_column(Uuid)
    # snake_case verb phrase read as "<from> <relation> <to>"; see
    # app.schemas.links.SUGGESTED_RELATIONS for the common vocabulary.
    relation: Mapped[str] = mapped_column(String(50))
    note: Mapped[str | None] = mapped_column(Text)


class Activity(IdMixin, Base):
    """Append-only audit log of every change made through the service layer."""

    __tablename__ = "activity_log"
    __table_args__ = (Index(None, "entity_type", "entity_id", "occurred_at"),)

    occurred_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, server_default=func.now(), index=True
    )
    actor: Mapped[Actor] = mapped_column(enum_column(Actor, "actor"))
    action: Mapped[ActivityAction] = mapped_column(enum_column(ActivityAction, "action"))
    # A core entity type, or "source" / "link".
    entity_type: Mapped[str] = mapped_column(String(32))
    entity_id: Mapped[uuid.UUID] = mapped_column(Uuid)
    summary: Mapped[str] = mapped_column(String(500))
    # created: the initial values; updated: {"field": [old, new]}; deleted: the final values.
    changes: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict, server_default="{}")
