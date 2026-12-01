"""Request and response schemas for the assistant API."""

import uuid
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field

from app.agent.assistant import AgentAction, AgentReply
from app.llm.capabilities import AgentMode, CapabilityReport
from app.models.enums import MessageRole
from app.schemas.common import InputModel, ListFilters, ReadModel, text_field
from app.schemas.entities import TimeZoneName

__all__ = ["AgentAction", "AgentReply"]


class ChatRequest(InputModel):
    message: text_field(4000) = Field(description="What the user said")
    conversation_id: uuid.UUID | None = Field(
        default=None, description="Continue this conversation; omit to start a new one"
    )
    timezone: TimeZoneName | None = Field(
        default=None, description="User's time zone; defaults to DEFAULT_TIMEZONE"
    )


class ToolInfo(BaseModel):
    name: str
    description: str
    permission: Literal["read", "write"]
    # Integration the tool comes from (Gmail, an MCP server); null = built in.
    origin: str | None = None


class AssistantStatus(BaseModel):
    model: str | None
    mode_setting: Literal["auto", "tools", "json", "chat_only"]
    mode: AgentMode | None = Field(
        description="Mode in use; null in auto mode until the capability tests have run"
    )
    capabilities: CapabilityReport | None
    allow_writes: bool
    auto_memory: bool = True
    tools: list[ToolInfo]


class ConversationRead(ReadModel):
    id: uuid.UUID
    title: str
    created_at: datetime
    updated_at: datetime


class MessageRead(ReadModel):
    id: uuid.UUID
    seq: int
    role: MessageRole
    content: str
    tool_calls: list[dict[str, Any]]
    tool_name: str | None
    # Assistant answers: memories and records given to the model as context.
    recalled: list[dict[str, Any]]
    model: str | None
    mode: str | None
    created_at: datetime


class ConversationDetail(ConversationRead):
    messages: list[MessageRead]


class ConversationFilters(ListFilters):
    pass
