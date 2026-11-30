"""Schemas for memories and search."""

import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

from app.models.enums import EntityType, MemoryKind, MemoryStatus
from app.schemas.common import ListFilters, RecordRead, UpdateModel, text_field
from app.schemas.entities import ProvenanceInput

MemoryText = text_field(2000)


class MemoryCreate(ProvenanceInput):
    content: MemoryText = Field(description="One lasting fact, preference or instruction")
    kind: MemoryKind = MemoryKind.fact
    status: MemoryStatus = MemoryStatus.active
    person_id: uuid.UUID | None = Field(default=None, description="The person it is about")
    project_id: uuid.UUID | None = Field(default=None, description="The project it is about")


class MemoryUpdate(UpdateModel):
    required_fields = frozenset({"content", "kind", "status"})
    content: MemoryText | None = None
    kind: MemoryKind | None = None
    status: MemoryStatus | None = None
    person_id: uuid.UUID | None = None
    project_id: uuid.UUID | None = None


class MemoryRead(RecordRead):
    content: str
    kind: MemoryKind
    status: MemoryStatus
    person_id: uuid.UUID | None
    project_id: uuid.UUID | None
    last_recalled_at: datetime | None


class MemoryFilters(ListFilters):
    kind: MemoryKind | None = None
    status: MemoryStatus | None = Field(
        default=MemoryStatus.active, description="Defaults to active memories"
    )
    person_id: uuid.UUID | None = None
    project_id: uuid.UUID | None = None


# --- search -------------------------------------------------------------------

SearchMode = Literal["hybrid", "keyword"]


class SearchQuery(BaseModel):
    q: str = Field(min_length=1, max_length=500)
    types: list[EntityType] | None = Field(default=None, description="Limit to these record types")
    limit: int = Field(default=20, ge=1, le=50)


class SearchHit(BaseModel):
    entity_type: EntityType
    id: uuid.UUID
    title: str
    snippet: str
    score: float = Field(description="Combined rank score; higher is better")
    similarity: float | None = Field(
        default=None, description="Cosine similarity of the meaning match, when there is one"
    )
    matched_by: list[Literal["semantic", "keyword"]]


class SearchResponse(BaseModel):
    query: str
    mode: SearchMode
    embedding_model: str | None
    notice: str | None = None
    hits: list[SearchHit]


class IndexCounts(BaseModel):
    entity_type: EntityType
    records: int
    indexed: int


class IndexStatus(BaseModel):
    embedding_model: str | None
    available: bool
    notice: str | None = None
    pending: int
    types: list[IndexCounts]


class ReindexResult(BaseModel):
    embedding_model: str
    embedded: int
    unchanged: int
    pending: int
