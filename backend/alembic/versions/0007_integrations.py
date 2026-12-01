"""Integrations: connections to Google and MCP servers, and their sync runs.

Revision ID: 0007_integrations
Revises: 0006_automation
Create Date: 2026-12-01
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "0007_integrations"
down_revision: str | None = "0006_automation"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _enum(name: str, *values: str) -> sa.Enum:
    return sa.Enum(*values, name=name, native_enum=False, create_constraint=True, length=32)


def upgrade() -> None:
    op.create_table(
        "integrations",
        sa.Column("kind", _enum("kind", "google", "mcp"), nullable=False),
        sa.Column("name", sa.String(length=200), nullable=False),
        sa.Column("enabled", sa.Boolean(), server_default="true", nullable=False),
        sa.Column(
            "status",
            _enum("status", "pending", "connected", "needs_auth", "error"),
            server_default="pending",
            nullable=False,
        ),
        sa.Column("account", sa.String(length=320), nullable=True),
        sa.Column(
            "config", postgresql.JSONB(astext_type=sa.Text()), server_default="{}", nullable=False
        ),
        sa.Column("secret", sa.Text(), nullable=True),
        sa.Column(
            "state", postgresql.JSONB(astext_type=sa.Text()), server_default="{}", nullable=False
        ),
        sa.Column("next_sync_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_sync_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_error", sa.Text(), nullable=True),
        sa.Column("id", sa.Uuid(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_integrations")),
    )
    op.create_index(
        op.f("ix_integrations_next_sync_at"), "integrations", ["next_sync_at"], unique=False
    )
    op.add_column("job_runs", sa.Column("integration_id", sa.Uuid(), nullable=True))
    op.create_foreign_key(
        op.f("fk_job_runs_integration_id_integrations"),
        "job_runs",
        "integrations",
        ["integration_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.create_index(
        op.f("ix_job_runs_integration_id"), "job_runs", ["integration_id"], unique=False
    )


def downgrade() -> None:
    op.drop_index(op.f("ix_job_runs_integration_id"), table_name="job_runs")
    op.drop_constraint(
        op.f("fk_job_runs_integration_id_integrations"), "job_runs", type_="foreignkey"
    )
    op.drop_column("job_runs", "integration_id")
    op.drop_index(op.f("ix_integrations_next_sync_at"), table_name="integrations")
    op.drop_table("integrations")
