"""When a scheduled automation runs next.

`daily` schedules are wall-clock times in the automation's own time zone, so
"08:00" stays 08:00 across daylight-saving changes. A time that does not
exist on a given day (clocks jumping forward) runs just after the gap; an
ambiguous one (clocks going back) runs at its first occurrence.
"""

from datetime import UTC, date, datetime, time, timedelta

from app.models.enums import ScheduleKind
from app.services.recurrence import get_zone

WEEKDAY_NAMES = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]


def parse_time_of_day(value: str) -> time:
    text = value.strip()
    if len(text) == 4 and text[1] == ":":  # 8:00 -> 08:00
        text = "0" + text
    try:
        parsed = time.fromisoformat(text)
    except ValueError as exc:
        raise ValueError(f"'{value}' is not a time of day; use HH:MM, e.g. 08:00") from exc
    return parsed.replace(second=0, microsecond=0)


def local_instant(day: date, at: time, timezone: str) -> datetime:
    """A wall-clock time on a day in a zone, as a UTC instant."""
    zone = get_zone(timezone)
    naive = datetime.combine(day, at)
    # Round-trip through UTC to normalise times inside a DST gap.
    return naive.replace(tzinfo=zone).astimezone(UTC)


def next_run(
    *,
    schedule: ScheduleKind,
    after: datetime,
    timezone: str,
    time_of_day: str | None = None,
    weekdays: list[int] | None = None,
    interval_minutes: int | None = None,
) -> datetime | None:
    """The first run strictly after `after`, or None if the schedule never runs."""
    if schedule == ScheduleKind.interval:
        if not interval_minutes or interval_minutes <= 0:
            return None
        return after + timedelta(minutes=interval_minutes)

    if not time_of_day:
        return None
    days = set(weekdays if weekdays is not None else range(7))
    if not days:
        return None
    at = parse_time_of_day(time_of_day)
    zone = get_zone(timezone)
    today = after.astimezone(zone).date()
    for offset in range(0, 9):
        day = today + timedelta(days=offset)
        if day.weekday() not in days:
            continue
        candidate = local_instant(day, at, timezone)
        if candidate > after:
            return candidate
    return None


def describe(
    *,
    schedule: ScheduleKind,
    time_of_day: str | None,
    weekdays: list[int] | None,
    interval_minutes: int | None,
) -> str:
    """'Every day at 08:00', 'Mon-Fri at 08:00', 'Every 30 minutes'."""
    if schedule == ScheduleKind.interval:
        n = interval_minutes or 0
        if n % 60 == 0 and n >= 60:
            hours = n // 60
            return "Every hour" if hours == 1 else f"Every {hours} hours"
        return f"Every {n} minutes"
    days = sorted(set(weekdays or []))
    if days == list(range(7)):
        when = "Every day"
    elif days == [0, 1, 2, 3, 4]:
        when = "Weekdays"
    elif days == [5, 6]:
        when = "Weekends"
    else:
        when = ", ".join(WEEKDAY_NAMES[d] for d in days)
    return f"{when} at {time_of_day}"
