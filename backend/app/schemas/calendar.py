"""Schemas for the calendar view: event occurrences and tasks due in a time range."""

import uuid
from datetime import datetime, timedelta

from pydantic import AwareDatetime, BaseModel, Field, model_validator

from app.models.enums import EventStatus
from app.schemas.common import InputModel
from app.schemas.entities import TaskRead

MAX_RANGE = timedelta(days=400)


class CalendarQuery(InputModel):
    start: AwareDatetime = Field(description="Range start (inclusive)")
    end: AwareDatetime = Field(description="Range end (exclusive); at most 400 days after start")
    include_tasks: bool = Field(default=True, description="Also return tasks due in the range")
    include_cancelled: bool = Field(default=False, description="Include cancelled events")

    @model_validator(mode="after")
    def _valid_range(self):
        if self.end <= self.start:
            raise ValueError("end must be after start")
        if self.end - self.start > MAX_RANGE:
            raise ValueError("the range can span at most 400 days")
        return self


class EventOccurrence(BaseModel):
    """One occurrence of an event. A one-off event has exactly one."""

    event_id: uuid.UUID
    title: str
    location: str | None
    starts_at: datetime
    ends_at: datetime | None
    all_day: bool
    timezone: str
    status: EventStatus
    recurring: bool
    project_id: uuid.UUID | None


class CalendarRange(BaseModel):
    start: datetime
    end: datetime
    occurrences: list[EventOccurrence] = Field(description="Ordered by start time")
    tasks: list[TaskRead] = Field(description="Tasks due in the range, ordered by due time")
    truncated: bool = Field(
        description="True when the range held more occurrences or tasks than are returned"
    )
