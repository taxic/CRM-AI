"""Request and response schemas for integrations (Phase 7).

Credentials go in (headers, environment variables) but never come out: reads
show only which header and variable names are set.
"""

import uuid
from datetime import datetime
from typing import Annotated, Any, Literal

from pydantic import BaseModel, Field, StringConstraints

from app.models.enums import IntegrationKind, IntegrationStatus
from app.schemas.common import InputModel, Name, ReadModel

Permission = Literal["read", "write"]
Transport = Literal["http", "stdio"]
Value = Annotated[str, StringConstraints(max_length=4000)]
HeaderName = Annotated[
    str, StringConstraints(min_length=1, max_length=100, pattern=r"^[A-Za-z0-9-]+$")
]
EnvName = Annotated[
    str, StringConstraints(min_length=1, max_length=100, pattern=r"^[A-Za-z_][A-Za-z0-9_]*$")
]
HeaderMap = dict[HeaderName, Value]
EnvMap = dict[EnvName, Value]


class IntegrationsInfo(BaseModel):
    """What is set up on the server side (in .env)."""

    secret_key_set: bool
    google_configured: bool
    google_redirect_uri: str
    mcp_allow_stdio: bool
    sync_minutes: int


class CalendarChoice(BaseModel):
    id: str
    name: str
    primary: bool = False
    timezone: str = "UTC"
    selected: bool = False


class McpToolRead(BaseModel):
    name: str
    description: str = ""
    enabled: bool = False
    permission: Permission = "write"
    read_only_hint: bool = False
    # The name the assistant sees.
    assistant_name: str = ""
    input_schema: dict[str, Any] = Field(default_factory=dict)


class IntegrationRead(ReadModel):
    id: uuid.UUID
    kind: IntegrationKind
    name: str
    enabled: bool
    status: IntegrationStatus
    account: str | None
    next_sync_at: datetime | None
    last_sync_at: datetime | None
    last_error: str | None
    created_at: datetime
    updated_at: datetime
    # Google
    calendar: bool = False
    gmail: bool = False
    calendars: list[CalendarChoice] = []
    imported_events: int | None = None
    imported_emails: int | None = None
    # MCP
    transport: Transport | None = None
    url: str | None = None
    command: str | None = None
    args: list[str] = []
    header_names: list[str] = []
    env_names: list[str] = []
    tools: list[McpToolRead] = []


class GoogleConnect(InputModel):
    calendar: bool = True
    gmail: bool = True
    # Sign in again for an existing connection (expired, or to add access).
    integration_id: uuid.UUID | None = None


class GoogleConnectStarted(BaseModel):
    integration_id: uuid.UUID
    auth_url: str


class GoogleCallback(InputModel):
    code: str | None = None
    state: str | None = None
    # The whole address Google redirected to, pasted by the user.
    url: Annotated[str, StringConstraints(max_length=8000)] | None = None


class McpCreate(InputModel):
    name: Name
    transport: Transport = "http"
    url: Annotated[str, StringConstraints(strip_whitespace=True, max_length=2000)] | None = None
    command: Annotated[str, StringConstraints(strip_whitespace=True, max_length=500)] | None = None
    args: list[Annotated[str, StringConstraints(max_length=1000)]] = Field(
        default_factory=list, max_length=50
    )
    headers: HeaderMap = Field(default_factory=dict, description="e.g. Authorization")
    env: EnvMap = Field(default_factory=dict, description="stdio servers only")


class McpToolChoice(InputModel):
    name: str
    enabled: bool | None = None
    permission: Permission | None = None


class IntegrationUpdate(InputModel):
    name: Name | None = None
    enabled: bool | None = None
    # Google
    calendar: bool | None = None
    gmail: bool | None = None
    calendars: list[str] | None = Field(
        default=None, description="Ids of the calendars to import; the others are removed"
    )
    # MCP
    url: Annotated[str, StringConstraints(strip_whitespace=True, max_length=2000)] | None = None
    command: Annotated[str, StringConstraints(strip_whitespace=True, max_length=500)] | None = None
    args: list[Annotated[str, StringConstraints(max_length=1000)]] | None = None
    headers: HeaderMap | None = Field(default=None, description="Replaces all headers")
    env: EnvMap | None = Field(default=None, description="Replaces all variables")
    tools: list[McpToolChoice] | None = None


class SyncQueued(BaseModel):
    id: uuid.UUID
    next_sync_at: datetime | None
