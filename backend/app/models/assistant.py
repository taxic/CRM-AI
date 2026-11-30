"""Assistant conversations: every message, tool call and tool result is kept.

This is the record of what the assistant was asked, what it decided to do and
what happened. Changes it made to data are also in the activity log (actor
`assistant`), like any other write.
"""

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import DateTime, ForeignKey, Index, String, Text, Uuid, func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base
from app.models.common import IdMixin, TimestampMixin, enum_column, utcnow
from app.models.enums import MessageRole


class Conversation(IdMixin, TimestampMixin, Base):
    __tablename__ = "assistant_conversations"

    title: Mapped[str] = mapped_column(String(200))

    messages: Mapped[list["ConversationMessage"]] = relationship(
        back_populates="conversation",
        cascade="all, delete-orphan",
        order_by="ConversationMessage.seq",
    )


class ConversationMessage(IdMixin, Base):
    __tablename__ = "assistant_messages"
    __table_args__ = (Index(None, "conversation_id", "seq", unique=True),)

    conversation_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("assistant_conversations.id", ondelete="CASCADE")
    )
    # Position within the conversation (0, 1, 2...), so order never depends
    # on timestamps that can collide.
    seq: Mapped[int]
    role: Mapped[MessageRole] = mapped_column(enum_column(MessageRole, "role"))
    content: Mapped[str] = mapped_column(Text, default="", server_default="")
    # role=assistant: the tool calls it asked for. role=tool: name + result.
    tool_calls: Mapped[list[dict[str, Any]]] = mapped_column(
        JSONB, default=list, server_default="[]"
    )
    tool_name: Mapped[str | None] = mapped_column(String(100))
    # role=assistant answers: the memories and records retrieved as context
    # for this answer ({entity_type, id, title}), so the UI can show them.
    recalled: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, default=list, server_default="[]")
    # Which model and agent mode produced an assistant message.
    model: Mapped[str | None] = mapped_column(String(200))
    mode: Mapped[str | None] = mapped_column(String(32))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, server_default=func.now()
    )

    conversation: Mapped[Conversation] = relationship(back_populates="messages")
