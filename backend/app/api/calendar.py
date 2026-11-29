"""Calendar view.

    GET /api/calendar?start=...&end=...   event occurrences and tasks due in a range

Create, update and delete events and tasks through /api/events and /api/tasks.
"""

from typing import Annotated

from fastapi import APIRouter, Query

from app.api.entities import SessionDep
from app.schemas.calendar import CalendarQuery, CalendarRange
from app.services.calendar import calendar_range

router = APIRouter(prefix="/api", tags=["calendar"])


@router.get("/calendar", response_model=CalendarRange, summary="Events and tasks in a range")
async def get_calendar(session: SessionDep, query: Annotated[CalendarQuery, Query()]):
    """Every event occurrence overlapping [start, end), with repeats expanded in each
    event's own time zone, plus tasks due in the range (cancelled tasks excluded)."""
    return await calendar_range(session, query)
