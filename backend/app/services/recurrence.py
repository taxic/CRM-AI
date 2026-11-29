"""Time zones and repeating events.

Pure functions with no database access, so they can be tested on their own.

An event stores its instants in UTC (`starts_at`, `ends_at`) plus the IANA
time zone it was scheduled in (`timezone`). A repeating event also stores an
RFC 5545 RRULE (`recurrence_rule`, without DTSTART). Repeats are expanded in
the event's own time zone, on wall-clock time: a weekly 09:00 meeting in
Europe/London stays at 09:00 local time when the clocks change, and its UTC
instant moves instead. That is what people expect from a calendar.

Only whole series are supported: editing or cancelling a single occurrence
(RECURRENCE-ID / EXDATE) is not implemented yet.
"""

from collections.abc import Iterator
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from functools import lru_cache
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from dateutil.rrule import rrule, rrulestr

# Sub-daily repeats (HOURLY, MINUTELY, SECONDLY) are not useful for a personal
# calendar and could produce huge expansions, so they are rejected.
ALLOWED_FREQUENCIES = {"DAILY", "WEEKLY", "MONTHLY", "YEARLY"}
MAX_RULE_LENGTH = 500


class RecurrenceError(ValueError):
    pass


@lru_cache(maxsize=512)
def get_zone(name: str) -> ZoneInfo:
    try:
        return ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError) as exc:
        raise RecurrenceError(f"unknown time zone {name!r}; use an IANA name") from exc


def validate_timezone(name: str) -> str:
    name = name.strip()
    if not name or len(name) > 64:
        raise RecurrenceError("time zone must be an IANA name such as 'Europe/London'")
    get_zone(name)
    return name


def normalize_rule(rule: str) -> str:
    """Validate an RRULE and return it in a canonical form (no 'RRULE:' prefix, upper case)."""
    text = rule.strip()
    if text.upper().startswith("RRULE:"):
        text = text[len("RRULE:") :]
    text = text.strip().upper()
    if not text:
        raise RecurrenceError("recurrence_rule is empty")
    if len(text) > MAX_RULE_LENGTH:
        raise RecurrenceError(f"recurrence_rule is longer than {MAX_RULE_LENGTH} characters")
    if "\n" in text or "DTSTART" in text or "EXDATE" in text or "RDATE" in text:
        raise RecurrenceError("recurrence_rule must be a single RRULE, without DTSTART")
    if _part(text, "UNTIL").endswith("Z"):
        raise RecurrenceError(
            "UNTIL must be a local date or time in the event's time zone (no trailing 'Z')"
        )
    if _part(text, "FREQ") not in ALLOWED_FREQUENCIES:
        raise RecurrenceError("only DAILY, WEEKLY, MONTHLY and YEARLY repeats are supported")
    _parse(text, datetime(2000, 1, 1))
    return text


def _part(text: str, name: str) -> str:
    for part in text.split(";"):
        key, _, value = part.partition("=")
        if key.strip() == name:
            return value.strip()
    return ""


def _parse(text: str, dtstart: datetime) -> rrule:
    try:
        parsed = rrulestr(text, dtstart=dtstart)
    except (ValueError, TypeError, KeyError) as exc:
        raise RecurrenceError(f"invalid recurrence_rule: {exc}") from exc
    if not isinstance(parsed, rrule):
        raise RecurrenceError("recurrence_rule must be a single RRULE")
    return parsed


@dataclass(frozen=True)
class Occurrence:
    starts_at: datetime
    ends_at: datetime | None


def _local(instant: datetime, zone: ZoneInfo) -> datetime:
    """The wall-clock time of an instant in a zone, as a naive datetime."""
    return instant.astimezone(zone).replace(tzinfo=None)


def _instant(local: datetime, zone: ZoneInfo) -> datetime:
    """A naive wall-clock time in a zone, as a UTC instant.

    Ambiguous times (clocks going back) take the first occurrence; times that
    do not exist (clocks going forward) are shifted forward by the gap.
    """
    return local.replace(tzinfo=zone).astimezone(UTC)


def overlaps(occ: Occurrence, window_start: datetime, window_end: datetime) -> bool:
    """Whether an occurrence touches [window_start, window_end).

    An event's end is exclusive, so an event ending exactly when the window
    starts is not in it. An event without an end is a point in time.
    """
    if occ.starts_at >= window_end:
        return False
    if occ.ends_at is None or occ.ends_at == occ.starts_at:
        return occ.starts_at >= window_start
    return occ.ends_at > window_start


def occurrences(
    *,
    starts_at: datetime,
    ends_at: datetime | None,
    timezone: str,
    rule: str | None,
    window_start: datetime,
    window_end: datetime,
    limit: int,
) -> Iterator[Occurrence]:
    """Occurrences of an event that overlap [window_start, window_end), in order.

    Yields at most `limit` occurrences.
    """
    if limit <= 0:
        return
    if not rule:
        occ = Occurrence(starts_at, ends_at)
        if overlaps(occ, window_start, window_end):
            yield occ
        return

    zone = get_zone(timezone)
    local_start = _local(starts_at, zone)
    # Durations are wall-clock, so a 09:00-10:00 meeting is 09:00-10:00 on
    # every repeat, including across daylight-saving changes.
    local_duration = _local(ends_at, zone) - local_start if ends_at is not None else None
    series = _parse(rule, local_start)

    # Start searching early enough to catch an occurrence that began before
    # the window but is still running; a day of margin covers any UTC offset.
    margin = (local_duration or timedelta(0)) + timedelta(days=1)
    search_from = max(local_start, _local(window_start, zone) - margin)
    search_to = _local(window_end, zone) + timedelta(days=1)

    count = 0
    for local in series.xafter(search_from, inc=True):
        if local > search_to:
            break
        occ = Occurrence(
            _instant(local, zone),
            _instant(local + local_duration, zone) if local_duration is not None else None,
        )
        if occ.starts_at >= window_end:
            break
        if overlaps(occ, window_start, window_end):
            yield occ
            count += 1
            if count >= limit:
                return
