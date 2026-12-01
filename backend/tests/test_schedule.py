"""Automation schedules: next run times, daylight saving, descriptions (no database)."""

from datetime import UTC, datetime

import pytest

from app.models.enums import ScheduleKind
from app.schemas.automation import AutomationCreate
from app.services.schedule import describe, next_run


def at(text: str) -> datetime:
    return datetime.fromisoformat(text).astimezone(UTC)


def daily(after: str, time_of_day="08:00", weekdays=None, tz="Europe/London"):
    return next_run(
        schedule=ScheduleKind.daily,
        after=at(after),
        timezone=tz,
        time_of_day=time_of_day,
        weekdays=weekdays,
    )


def test_daily_later_today_or_tomorrow():
    assert daily("2026-12-01T07:00+00:00") == at("2026-12-01T08:00+00:00")
    # Exactly at the run time: the next one is tomorrow (strictly after).
    assert daily("2026-12-01T08:00+00:00") == at("2026-12-02T08:00+00:00")


def test_weekdays_only_skips_the_weekend():
    # Friday 4 Dec 2026, after 08:00 -> Monday 7 Dec.
    assert daily("2026-12-04T09:00+00:00", weekdays=[0, 1, 2, 3, 4]) == at("2026-12-07T08:00+00:00")


def test_wall_clock_time_is_kept_across_daylight_saving():
    # London moves to UTC+1 on 29 March 2026: 08:00 local is then 07:00 UTC.
    assert daily("2026-03-28T09:00+00:00") == at("2026-03-29T07:00+00:00")
    # 01:30 does not exist that night; it runs just after the gap.
    assert daily("2026-03-28T09:00+00:00", time_of_day="01:30") == at("2026-03-29T01:30+00:00")


def test_other_time_zones():
    assert daily("2026-12-01T00:00Z", tz="America/New_York") == at("2026-12-01T13:00Z")


def test_interval_and_never():
    after = at("2026-12-01T08:00Z")
    assert next_run(
        schedule=ScheduleKind.interval, after=after, timezone="UTC", interval_minutes=90
    ) == at("2026-12-01T09:30Z")
    assert daily("2026-12-01T08:00Z", weekdays=[]) is None


def test_descriptions():
    d = dict(time_of_day="08:00", interval_minutes=None)
    assert (
        describe(schedule=ScheduleKind.daily, weekdays=list(range(7)), **d) == "Every day at 08:00"
    )
    assert (
        describe(schedule=ScheduleKind.daily, weekdays=[0, 1, 2, 3, 4], **d) == "Weekdays at 08:00"
    )
    assert describe(schedule=ScheduleKind.daily, weekdays=[0, 2], **d) == "Mon, Wed at 08:00"
    assert (
        describe(
            schedule=ScheduleKind.interval, time_of_day=None, weekdays=[], interval_minutes=120
        )
        == "Every 2 hours"
    )


@pytest.mark.parametrize(
    "body, message",
    [
        ({"schedule": "daily"}, "time_of_day is required"),
        ({"schedule": "interval"}, "interval_minutes is required"),
        ({"schedule": "daily", "time_of_day": "25:00"}, "not a time of day"),
        ({"schedule": "daily", "time_of_day": "08:00", "timezone": "Mars/Base"}, "time zone"),
        ({"schedule": "interval", "interval_minutes": 1}, "greater than or equal to 5"),
    ],
)
def test_invalid_schedules(body, message):
    with pytest.raises(ValueError, match=message):
        AutomationCreate(name="x", action="notify", message="hi", **body)
