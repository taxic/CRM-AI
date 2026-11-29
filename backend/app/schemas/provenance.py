"""Schemas for sources, entity links and the activity log."""

import uuid
from datetime import datetime
from typing import Annotated, Any

from pydantic import AwareDatetime, BeforeValidator, Field, StringConstraints

from app.models.enums import ActivityAction, Actor, EntityType, SourceKind
from app.schemas.common import InputModel, Limit, LongText, Offset, ReadModel, Title

# --- Sources --------------------------------------------------------------


class SourceCreate(InputModel):
    kind: SourceKind
    external_id: Annotated[str, StringConstraints(min_length=1, max_length=500)] | None = Field(
        default=None,
        description="Id in the originating system. Re-posting the same kind + external_id "
        "returns the existing source instead of creating a duplicate.",
    )
    uri: Annotated[str, StringConstraints(max_length=4000)] | None = None
    title: Title | None = None
    excerpt: LongText | None = Field(
        default=None, description="The exact text the information was taken from"
    )
    captured_at: AwareDatetime | None = Field(
        default=None, description="When the original item was created; defaults to now"
    )
    metadata: dict[str, Any] = Field(default_factory=dict)


class SourceRead(ReadModel):
    id: uuid.UUID
    kind: SourceKind
    external_id: str | None
    uri: str | None
    title: str | None
    excerpt: str | None
    captured_at: datetime
    metadata: dict[str, Any] = Field(validation_alias="meta")
    origin: Actor
    created_at: datetime


class DerivedRecord(ReadModel):
    entity_type: EntityType
    id: uuid.UUID
    label: str


class SourceDetail(SourceRead):
    records: list[DerivedRecord] = Field(
        default_factory=list, description="Records whose provenance is this source"
    )


class SourceFilters(InputModel):
    kind: SourceKind | None = None
    limit: Limit = 50
    offset: Offset = 0


# --- Links ----------------------------------------------------------------

Relation = Annotated[
    str,
    BeforeValidator(lambda v: v.strip().lower() if isinstance(v, str) else v),
    StringConstraints(pattern=r"^[a-z][a-z0-9_]{1,49}$"),
]

# Common relations, read as "<from> <relation> <to>". Others are allowed as
# long as they are snake_case; keeping to this list makes data easier to query.
SUGGESTED_RELATIONS: dict[str, str] = {
    "related_to": "general association",
    "derived_from": "was created from (e.g. a task derived_from an email interaction)",
    "about": "concerns or is on the subject of",
    "mentions": "refers to",
    "follow_up_of": "is a follow-up to",
    "blocks": "must be finished before the other can proceed",
    "depends_on": "cannot proceed until the other is done",
    "waiting_on": "is waiting for a person or item",
    "scheduled_as": "is being worked on in (task scheduled_as event)",
    "knows": "person knows person",
    "works_with": "person works with person",
    "reports_to": "person reports to person",
    "family_of": "person is family of person",
    "member_of": "person is a member of project",
}


class LinkCreate(InputModel):
    from_type: EntityType
    from_id: uuid.UUID
    to_type: EntityType
    to_id: uuid.UUID
    relation: Relation = "related_to"
    note: LongText | None = None
    source_id: uuid.UUID | None = None


class LinkRead(ReadModel):
    id: uuid.UUID
    from_type: EntityType
    from_id: uuid.UUID
    to_type: EntityType
    to_id: uuid.UUID
    relation: str
    note: str | None
    source_id: uuid.UUID | None
    origin: Actor
    created_at: datetime


class LinkFilters(InputModel):
    entity_type: EntityType | None = Field(
        default=None, description="With entity_id: links where this entity is either end"
    )
    entity_id: uuid.UUID | None = None
    relation: Relation | None = None
    limit: Limit = 100
    offset: Offset = 0


# --- Activity -------------------------------------------------------------


class ActivityRead(ReadModel):
    id: uuid.UUID
    occurred_at: datetime
    actor: Actor
    action: ActivityAction
    entity_type: str
    entity_id: uuid.UUID
    summary: str
    changes: dict[str, Any]


class ActivityFilters(InputModel):
    entity_type: str | None = Field(default=None, max_length=32)
    entity_id: uuid.UUID | None = None
    actor: Actor | None = None
    limit: Limit = 50
    offset: Offset = 0
