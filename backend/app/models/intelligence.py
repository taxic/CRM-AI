"""Phase 8: agent runs (LangGraph), follow-up suggestions and daily briefings.

* `AgentRun` is one assistant run, which is one LangGraph thread. A run that
  proposed changes needing approval is paused (`waiting`) and its graph state
  is kept in `agent_checkpoints`; the worker resumes it once every approval
  is decided, so the assistant can carry on with the next step.
* `AgentCheckpoint` / `AgentCheckpointWrite` are LangGraph's checkpoint store,
  kept in the app's own database and transaction (see app/agent/checkpoint.py).
  They are derived state: deleting them only means a paused run cannot resume.
* `Suggestion` is a follow-up the app proposes (reply to an email, catch up
  with someone, add a new contact...). Nothing happens until the user accepts
  it; accepting creates the proposed task, person or commitment.
* `Briefing` is the daily overview for one local date, rebuilt on demand.
"""

import uuid
from datetime import date, datetime
from typing import Any

from sqlalchemy import (
    Boolean,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    LargeBinary,
    String,
    Text,
    UniqueConstraint,
    Uuid,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base
from app.models.common import IdMixin, TimestampMixin, enum_column
from app.models.enums import (
    AgentRunStatus,
    EntityType,
    SuggestionKind,
    SuggestionStatus,
)


def _fk(table: str) -> Mapped[uuid.UUID | None]:
    return mapped_column(Uuid, ForeignKey(f"{table}.id", ondelete="SET NULL"), index=True)


class AgentRun(IdMixin, TimestampMixin, Base):
    __tablename__ = "agent_runs"

    status: Mapped[AgentRunStatus] = mapped_column(
        enum_column(AgentRunStatus, "status"),
        default=AgentRunStatus.running,
        server_default=AgentRunStatus.running.value,
        index=True,
    )
    conversation_id: Mapped[uuid.UUID | None] = _fk("assistant_conversations")
    automation_id: Mapped[uuid.UUID | None] = _fk("automations")
    timezone: Mapped[str] = mapped_column(String(64), default="UTC", server_default="UTC")
    unattended: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    # Conversation messages before this run's user message have seq < start_seq;
    # the first `saved_turns` turns of the run are already stored.
    start_seq: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    saved_turns: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    resumes: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    # Failed attempts to resume; the worker retries, then gives up.
    failures: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    next_attempt_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    error: Mapped[str | None] = mapped_column(Text)


class AgentCheckpoint(Base):
    __tablename__ = "agent_checkpoints"

    thread_id: Mapped[str] = mapped_column(String(100), primary_key=True)
    checkpoint_ns: Mapped[str] = mapped_column(String(200), primary_key=True)
    checkpoint_id: Mapped[str] = mapped_column(String(100), primary_key=True)
    parent_id: Mapped[str | None] = mapped_column(String(100))
    type: Mapped[str] = mapped_column(String(50))
    checkpoint: Mapped[bytes] = mapped_column(LargeBinary)
    meta_type: Mapped[str] = mapped_column(String(50))
    meta: Mapped[bytes] = mapped_column(LargeBinary)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=text("now()")
    )


class AgentCheckpointWrite(Base):
    __tablename__ = "agent_checkpoint_writes"

    thread_id: Mapped[str] = mapped_column(String(100), primary_key=True)
    checkpoint_ns: Mapped[str] = mapped_column(String(200), primary_key=True)
    checkpoint_id: Mapped[str] = mapped_column(String(100), primary_key=True)
    task_id: Mapped[str] = mapped_column(String(100), primary_key=True)
    idx: Mapped[int] = mapped_column(Integer, primary_key=True)
    channel: Mapped[str] = mapped_column(String(200))
    type: Mapped[str] = mapped_column(String(50))
    value: Mapped[bytes] = mapped_column(LargeBinary)
    task_path: Mapped[str] = mapped_column(String(500), default="", server_default="")


class Suggestion(IdMixin, TimestampMixin, Base):
    __tablename__ = "suggestions"
    __table_args__ = (
        # One suggestion per subject ("awaiting_reply:<thread>"): the detector
        # can run any number of times without duplicating, and a dismissed
        # suggestion does not come back.
        UniqueConstraint("dedupe_key"),
        Index(None, "status", "created_at"),
    )

    kind: Mapped[SuggestionKind] = mapped_column(enum_column(SuggestionKind, "kind"))
    status: Mapped[SuggestionStatus] = mapped_column(
        enum_column(SuggestionStatus, "status"),
        default=SuggestionStatus.pending,
        server_default=SuggestionStatus.pending.value,
    )
    dedupe_key: Mapped[str] = mapped_column(String(500))
    title: Mapped[str] = mapped_column(String(500))
    # Why it is suggested, in words ("You wrote on 2 Dec; no reply in 4 days").
    reason: Mapped[str | None] = mapped_column(Text)
    person_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("people.id", ondelete="CASCADE"), index=True
    )
    source_id: Mapped[uuid.UUID | None] = _fk("sources")
    # What accepting creates: {"task": {...}} | {"person": {...}} | {"commitment": {...}}.
    proposal: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict, server_default="{}")
    # The moment the suggestion is about (the email, the meeting's end...).
    occurred_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    snoozed_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # What accepting created.
    entity_type: Mapped[EntityType | None] = mapped_column(enum_column(EntityType, "entity_type"))
    entity_id: Mapped[uuid.UUID | None] = mapped_column(Uuid)


class Briefing(IdMixin, TimestampMixin, Base):
    __tablename__ = "briefings"
    __table_args__ = (UniqueConstraint("day", "timezone"),)

    day: Mapped[date] = mapped_column(Date)
    timezone: Mapped[str] = mapped_column(String(64))
    # The structured sections (agenda, priorities, follow-ups...), as served by the API.
    content: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict, server_default="{}")
    # A short written summary by the chat model, when one was available.
    summary: Mapped[str | None] = mapped_column(Text)
    model: Mapped[str | None] = mapped_column(String(200))
    summary_error: Mapped[str | None] = mapped_column(Text)
    generated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class AppState(Base):
    """Small named values the app keeps between runs (e.g. how far the
    follow-up detector has read) and simple display settings (units)."""

    __tablename__ = "app_state"

    key: Mapped[str] = mapped_column(String(100), primary_key=True)
    value: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict, server_default="{}")
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=text("now()")
    )
