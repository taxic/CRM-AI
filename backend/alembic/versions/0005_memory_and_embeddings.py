"""Long-term memory, the pgvector search index, and recalled context on answers.

Revision ID: 0005_memory_and_embeddings
Revises: 0004_assistant_conversations
Create Date: 2026-11-30
"""

from collections.abc import Sequence

import pgvector.sqlalchemy
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "0005_memory_and_embeddings"
down_revision: str | None = "0004_assistant_conversations"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

OLD_TYPES = "'person', 'project', 'task', 'event', 'commitment', 'interaction'"
NEW_TYPES = OLD_TYPES + ", 'memory'"


def _link_type_checks(values: str) -> None:
    # entity_links stores EntityType values under CHECK constraints; memories
    # can be linked like any other record.
    for column in ("from_type", "to_type"):
        name = op.f(f"ck_entity_links_{column}")
        op.drop_constraint(name, "entity_links", type_="check")
        op.create_check_constraint(name, "entity_links", f"{column} IN ({values})")


def upgrade() -> None:
    # Shipped with the pgvector/pgvector Postgres image used by docker-compose.
    op.execute("CREATE EXTENSION IF NOT EXISTS vector")

    op.create_table(
        "memories",
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column(
            "kind",
            sa.Enum(
                "fact",
                "preference",
                "instruction",
                name="kind",
                native_enum=False,
                create_constraint=True,
                length=32,
            ),
            server_default="fact",
            nullable=False,
        ),
        sa.Column(
            "status",
            sa.Enum(
                "active",
                "archived",
                name="status",
                native_enum=False,
                create_constraint=True,
                length=32,
            ),
            server_default="active",
            nullable=False,
        ),
        sa.Column("person_id", sa.Uuid(), nullable=True),
        sa.Column("project_id", sa.Uuid(), nullable=True),
        sa.Column("last_recalled_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("id", sa.Uuid(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("source_id", sa.Uuid(), nullable=True),
        sa.Column(
            "origin",
            sa.Enum(
                "user",
                "assistant",
                "integration",
                "system",
                name="origin",
                native_enum=False,
                create_constraint=True,
                length=32,
            ),
            server_default="user",
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["person_id"],
            ["people.id"],
            name=op.f("fk_memories_person_id_people"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["project_id"],
            ["projects.id"],
            name=op.f("fk_memories_project_id_projects"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["source_id"],
            ["sources.id"],
            name=op.f("fk_memories_source_id_sources"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_memories")),
    )
    op.create_index(op.f("ix_memories_person_id"), "memories", ["person_id"])
    op.create_index(op.f("ix_memories_project_id"), "memories", ["project_id"])
    op.create_index(op.f("ix_memories_source_id"), "memories", ["source_id"])
    op.create_index(op.f("ix_memories_status"), "memories", ["status"])

    op.create_table(
        "embeddings",
        sa.Column("entity_type", sa.String(length=32), nullable=False),
        sa.Column("entity_id", sa.Uuid(), nullable=False),
        sa.Column("model", sa.String(length=200), nullable=False),
        sa.Column("content_hash", sa.String(length=64), nullable=False),
        sa.Column("embedding", pgvector.sqlalchemy.Vector(), nullable=False),
        sa.Column(
            "indexed_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("id", sa.Uuid(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_embeddings")),
        sa.UniqueConstraint(
            "entity_type",
            "entity_id",
            "model",
            name=op.f("uq_embeddings_entity_type_entity_id_model"),
        ),
    )
    op.create_index(op.f("ix_embeddings_model_entity_type"), "embeddings", ["model", "entity_type"])

    op.add_column(
        "assistant_messages",
        sa.Column(
            "recalled",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default="[]",
            nullable=False,
        ),
    )
    _link_type_checks(NEW_TYPES)


def downgrade() -> None:
    op.execute("DELETE FROM entity_links WHERE from_type = 'memory' OR to_type = 'memory'")
    _link_type_checks(OLD_TYPES)
    op.drop_column("assistant_messages", "recalled")
    op.drop_index(op.f("ix_embeddings_model_entity_type"), table_name="embeddings")
    op.drop_table("embeddings")
    op.drop_index(op.f("ix_memories_status"), table_name="memories")
    op.drop_index(op.f("ix_memories_source_id"), table_name="memories")
    op.drop_index(op.f("ix_memories_project_id"), table_name="memories")
    op.drop_index(op.f("ix_memories_person_id"), table_name="memories")
    op.drop_table("memories")
    # The vector extension is left installed: other database objects may use it.
