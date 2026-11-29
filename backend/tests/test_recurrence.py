"""Time zone and repeat expansion, without a database."""

from datetime import UTC, datetime

import pytest

from app.services.recurrence import (
    Occurrence,
    RecurrenceError,
    normalize_rule,
    occurrences,
    overlaps,
    validate_timezone,
)


def utc(*args) -> datetime:
    return datetime(*args, tzinfo=UTC)


def expand(starts_at, ends_at, rule, window_start, window_end, tz="UTC", limit=1000):
    return list(
        occurrences(
            starts_at=starts_at,
            ends_at=ends_at,
            timezone=tz,
            rule=rule,
            window_start=window_start,
            window_end=window_end,
            limit=limit,
        )
    )


def test_validate_timezone():
    assert validate_timezone(" Europe/London ") == "Europe/London"
    for bad in ["", "Mars/Olympus", "../etc/passwd"]:
        with pytest.raises(RecurrenceError):
            validate_timezone(bad)


@pytest.mark.parametrize(
    "rule, expected",
    [
        ("FREQ=WEEKLY;BYDAY=MO", "FREQ=WEEKLY;BYDAY=MO"),
        ("rrule:freq=daily;count=3", "FREQ=DAILY;COUNT=3"),
        ("FREQ=MONTHLY;UNTIL=20270101", "FREQ=MONTHLY;UNTIL=20270101"),
    ],
)
def test_normalize_rule(rule, expected):
    assert normalize_rule(rule) == expected


@pytest.mark.parametrize(
    "rule",
    [
        "",
        "FREQ=HOURLY",
        "FREQ=SOMETIMES",
        "BYDAY=MO",
        "FREQ=WEEKLY;UNTIL=20270101T000000Z",
        "DTSTART:20260101T090000\nRRULE:FREQ=DAILY",
    ],
)
def test_normalize_rule_rejects(rule):
    with pytest.raises(RecurrenceError):
        normalize_rule(rule)


def test_one_off_event_overlap_rules():
    occ = Occurrence(utc(2026, 12, 1, 9), utc(2026, 12, 1, 10))
    assert overlaps(occ, utc(2026, 12, 1, 9, 30), utc(2026, 12, 2))
    # Ends are exclusive: ending exactly at the window start is outside it.
    assert not overlaps(occ, utc(2026, 12, 1, 10), utc(2026, 12, 2))
    assert not overlaps(occ, utc(2026, 11, 30), utc(2026, 12, 1, 9))
    point = Occurrence(utc(2026, 12, 1, 9), None)
    assert overlaps(point, utc(2026, 12, 1, 9), utc(2026, 12, 1, 10))
    assert not overlaps(point, utc(2026, 12, 1, 9, 1), utc(2026, 12, 1, 10))


def test_weekly_repeat_in_window():
    got = expand(
        utc(2026, 12, 7, 9),  # a Monday
        utc(2026, 12, 7, 10),
        "FREQ=WEEKLY",
        utc(2026, 12, 13),
        utc(2027, 1, 1),
    )
    assert [o.starts_at for o in got] == [
        utc(2026, 12, 14, 9),
        utc(2026, 12, 21, 9),
        utc(2026, 12, 28, 9),
    ]
    assert all((o.ends_at - o.starts_at).seconds == 3600 for o in got)


def test_repeat_keeps_local_time_across_dst():
    # 09:00 in London every Monday: 09:00 UTC in winter, 08:00 UTC in summer.
    got = expand(
        utc(2027, 3, 22, 9),
        utc(2027, 3, 22, 10),
        "FREQ=WEEKLY;COUNT=3",
        utc(2027, 3, 1),
        utc(2027, 5, 1),
        tz="Europe/London",
    )
    assert [o.starts_at for o in got] == [
        utc(2027, 3, 22, 9),
        utc(2027, 3, 29, 8),  # clocks went forward on 28 March
        utc(2027, 4, 5, 8),
    ]
    assert all(o.ends_at - o.starts_at == got[0].ends_at - got[0].starts_at for o in got)


def test_count_until_and_limit():
    start = utc(2026, 12, 1, 9)
    window = (utc(2026, 1, 1), utc(2027, 12, 31))
    assert len(expand(start, None, "FREQ=DAILY;COUNT=5", *window)) == 5
    assert len(expand(start, None, "FREQ=DAILY;UNTIL=20261203", *window)) == 2
    assert len(expand(start, None, "FREQ=DAILY;UNTIL=20261203T090000", *window)) == 3
    assert len(expand(start, None, "FREQ=DAILY", *window, limit=7)) == 7


def test_occurrence_that_started_before_window_is_included():
    # A three-day event repeating monthly; the window starts on its second day.
    got = expand(
        utc(2026, 12, 1),
        utc(2026, 12, 4),
        "FREQ=MONTHLY",
        utc(2027, 1, 2),
        utc(2027, 1, 3),
    )
    assert [o.starts_at for o in got] == [utc(2027, 1, 1)]


def test_all_day_repeat_in_local_zone():
    # An all-day event in Tokyo is midnight-to-midnight there (15:00 UTC the day before).
    got = expand(
        utc(2026, 11, 30, 15),
        utc(2026, 12, 1, 15),
        "FREQ=YEARLY",
        utc(2027, 11, 1),
        utc(2027, 12, 31),
        tz="Asia/Tokyo",
    )
    assert [(o.starts_at, o.ends_at) for o in got] == [
        (utc(2027, 11, 30, 15), utc(2027, 12, 1, 15))
    ]
