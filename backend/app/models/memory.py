"""Long-term memory and the semantic search index.

* `Memory` is a lasting fact, preference or instruction, written by the user
  or saved by the assistant. Like every core record it carries provenance
  (`origin`, `source_id`) and every change is in the activity log.
* `Embedding` is a derived index row: the vector of one record's text for one
  embedding model. It can always be rebuilt from the records, so it is not
  audited and is safe to delete (see app/services/search.py).
"""

import uuid
from datetime import datetime

from pgvector.sqlalchemy import Vector
from sqlalchemy import DateTime, ForeignKey, Index, String, Text, UniqueConstraint, Uuid, func
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base
from app.models.common import IdMixin, ProvenanceMixin, TimestampMixin, enum_column, utcnow
from app.models.enums import MemoryKind, MemoryStatus


class Memory(IdMixin, TimestampMixin, ProvenanceMixin, Base):
    __tablename__ = "memories"

    content: Mapped[str] = mapped_column(Text)
    kind: Mapped[MemoryKind] = mapped_column(
        enum_column(MemoryKind, "kind"), default=MemoryKind.fact, server_default="fact"
    )
    status: Mapped[MemoryStatus] = mapped_column(
        enum_column(MemoryStatus, "status"),
        default=MemoryStatus.active,
        server_default=MemoryStatus.active.value,
        index=True,
    )
    # Who or what the memory is about, when it is about someone or something.
    person_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("people.id", ondelete="SET NULL"), index=True
    )
    project_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("projects.id", ondelete="SET NULL"), index=True
    )
    # Last time the assistant was given this memory as context.
    last_recalled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class Embedding(IdMixin, Base):
    __tablename__ = "embeddings"
    __table_args__ = (
        UniqueConstraint("entity_type", "entity_id", "model"),
        Index(None, "model", "entity_type"),
    )

    entity_type: Mapped[str] = mapped_column(String(32))
    entity_id: Mapped[uuid.UUID] = mapped_column(Uuid)
    # The embedding model that produced the vector. Vectors from different
    # models are never compared; switching models means reindexing.
    model: Mapped[str] = mapped_column(String(200))
    # sha256 of the text that was embedded, to skip unchanged records.
    content_hash: Mapped[str] = mapped_column(String(64))
    # No fixed dimension: it depends on the model. Searches always filter by
    # model, so only vectors of one size are ever compared.
    embedding: Mapped[list[float]] = mapped_column(Vector())
    indexed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, server_default=func.now()
    )
