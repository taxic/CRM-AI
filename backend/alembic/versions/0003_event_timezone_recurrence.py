"""Events: time zone of origin and recurrence rule.

Existing events are given the UTC zone, which keeps their meaning unchanged.

Revision ID: 0003_event_tz_recurrence
Revises: 0002_core_data_model
Create Date: 2026-11-29
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0003_event_tz_recurrence"
down_revision: str | None = "0002_core_data_model"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "events",
        sa.Column("timezone", sa.String(length=64), server_default="UTC", nullable=False),
    )
    op.add_column("events", sa.Column("recurrence_rule", sa.String(length=500), nullable=True))


def downgrade() -> None:
    op.drop_column("events", "recurrence_rule")
    op.drop_column("events", "timezone")
