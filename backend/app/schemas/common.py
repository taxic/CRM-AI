"""Shared schema building blocks."""

import uuid
from datetime import datetime
from typing import Annotated, ClassVar

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

from app.models.enums import Actor


def text_field(max_length: int):
    """A required, trimmed, non-empty string."""
    return Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=1, max_length=max_length)
    ]


Name = text_field(200)
Title = text_field(500)
LongText = Annotated[str, StringConstraints(max_length=50_000)]

Limit = Annotated[int, Field(ge=1, le=200)]
Offset = Annotated[int, Field(ge=0)]


class InputModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class UpdateModel(InputModel):
    """PATCH body: only the fields that are sent are changed.

    Sending null clears an optional field. Fields listed in `required_fields`
    exist on every record, so null is rejected for them.
    """

    required_fields: ClassVar[frozenset[str]] = frozenset()

    @model_validator(mode="after")
    def _no_null_for_required(self):
        for name in self.model_fields_set & self.required_fields:
            if getattr(self, name) is None:
                raise ValueError(f"'{name}' cannot be null")
        return self


class ReadModel(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class RecordRead(ReadModel):
    id: uuid.UUID
    created_at: datetime
    updated_at: datetime
    source_id: uuid.UUID | None
    origin: Actor


class ListFilters(InputModel):
    q: str | None = Field(default=None, max_length=200, description="Case-insensitive search")
    limit: Limit = 50
    offset: Offset = 0


class Page[T](BaseModel):
    items: list[T]
    total: int
    limit: int
    offset: int
