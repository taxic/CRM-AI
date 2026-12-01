"""Integrations (Phase 7): connections to outside services.

One row per connection: a Google account, or an MCP server. Settings that are
safe to show live in `config`; passwords and tokens live in `secret`,
encrypted (see app/integrations/secrets.py) and never returned by the API or
shown to the model. `state` holds sync bookmarks (calendar sync tokens, the
time of the last mail import).
"""

from datetime import datetime
from typing import Any

from sqlalchemy import Boolean, DateTime, String, Text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base
from app.models.common import IdMixin, TimestampMixin, enum_column
from app.models.enums import IntegrationKind, IntegrationStatus


class Integration(IdMixin, TimestampMixin, Base):
    __tablename__ = "integrations"

    kind: Mapped[IntegrationKind] = mapped_column(enum_column(IntegrationKind, "kind"))
    name: Mapped[str] = mapped_column(String(200))
    enabled: Mapped[bool] = mapped_column(Boolean, default=True, server_default="true")
    status: Mapped[IntegrationStatus] = mapped_column(
        enum_column(IntegrationStatus, "status"),
        default=IntegrationStatus.pending,
        server_default=IntegrationStatus.pending.value,
    )
    # The signed-in account (e.g. a Google address), once known.
    account: Mapped[str | None] = mapped_column(String(320))
    config: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict, server_default="{}")
    secret: Mapped[str | None] = mapped_column(Text)
    state: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict, server_default="{}")
    # The worker syncs when this time has passed (null = not scheduled).
    next_sync_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), index=True)
    last_sync_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_error: Mapped[str | None] = mapped_column(Text)
