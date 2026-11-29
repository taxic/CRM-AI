"""Event time zones, repeats and the calendar range endpoint, against PostgreSQL."""

import pytest

from .test_entities import create

pytestmark = pytest.mark.usefixtures("migrated_db")

DEC = {"start": "2026-12-01T00:00:00Z", "end": "2027-01-01T00:00:00Z"}


def calendar(api, **params):
    r = api.get("/api/calendar", params={**DEC, **params})
    assert r.status_code == 200, r.text
    return r.json()


def test_event_timezone_and_rule_are_validated_and_stored(api):
    event = create(
        api,
        "events",
        title="Standup",
        starts_at="2026-12-07T09:00:00+00:00",
        ends_at="2026-12-07T09:15:00+00:00",
        timezone="Europe/London",
        recurrence_rule="rrule:freq=weekly;byday=mo,we",
    )
    assert event["timezone"] == "Europe/London"
    assert event["recurrence_rule"] == "FREQ=WEEKLY;BYDAY=MO,WE"

    # Defaults: UTC, not repeating.
    plain = create(api, "events", title="Call", starts_at="2026-12-02T09:00:00Z")
    assert (plain["timezone"], plain["recurrence_rule"]) == ("UTC", None)

    for bad in [{"timezone": "Nowhere/City"}, {"recurrence_rule": "FREQ=HOURLY"}]:
        r = api.post("/api/events", json={"title": "x", "starts_at": "2026-12-02T09:00:00Z", **bad})
        assert r.status_code == 422, bad
    r = api.patch(f"/api/events/{event['id']}", json={"timezone": None})
    assert r.status_code == 422

    # Stopping a repeat is a normal update, and audited.
    r = api.patch(f"/api/events/{event['id']}", json={"recurrence_rule": None})
    assert r.status_code == 200 and r.json()["recurrence_rule"] is None
    changes = api.get("/api/activity", params={"entity_id": event["id"]}).json()["items"][0]
    assert changes["changes"]["recurrence_rule"] == ["FREQ=WEEKLY;BYDAY=MO,WE", None]


def test_calendar_expands_repeats_and_lists_due_tasks_separately(api):
    weekly = create(
        api,
        "events",
        title="Team sync",
        starts_at="2026-11-02T10:00:00Z",  # series began before the range
        ends_at="2026-11-02T11:00:00Z",
        recurrence_rule="FREQ=WEEKLY;BYDAY=MO",
    )
    create(api, "events", title="Dentist", starts_at="2026-12-10T15:00:00Z")
    create(api, "events", title="Last year", starts_at="2025-12-10T15:00:00Z")
    create(
        api,
        "events",
        title="Cancelled",
        starts_at="2026-12-11T15:00:00Z",
        status="cancelled",
    )
    due = create(api, "tasks", title="File taxes", due_at="2026-12-15T17:00:00Z")
    create(api, "tasks", title="Undated")
    create(api, "tasks", title="Dropped", due_at="2026-12-15T17:00:00Z", status="cancelled")
    create(api, "tasks", title="Done", due_at="2026-12-16T17:00:00Z", status="done")

    body = calendar(api)
    occ = body["occurrences"]
    sync = [o for o in occ if o["event_id"] == weekly["id"]]
    assert [o["starts_at"][:10] for o in sync] == [
        "2026-12-07",
        "2026-12-14",
        "2026-12-21",
        "2026-12-28",
    ]
    assert all(o["recurring"] for o in sync)
    assert [o["title"] for o in occ if not o["recurring"]] == ["Dentist"]
    assert occ == sorted(occ, key=lambda o: o["starts_at"])
    # Tasks are listed apart from events; done tasks stay visible, cancelled ones do not.
    assert [t["title"] for t in body["tasks"]] == ["File taxes", "Done"]
    assert body["tasks"][0]["id"] == due["id"]
    assert body["truncated"] is False

    with_cancelled = calendar(api, include_cancelled=True, include_tasks=False)
    assert "Cancelled" in [o["title"] for o in with_cancelled["occurrences"]]
    assert with_cancelled["tasks"] == []

    # The events list includes the repeating series for a window it recurs in.
    r = api.get(
        "/api/events",
        params={"window_start": "2026-12-20T00:00:00Z", "window_end": "2026-12-22T00:00:00Z"},
    )
    assert [e["title"] for e in r.json()["items"]] == ["Team sync"]


def test_calendar_repeats_follow_local_time(api):
    create(
        api,
        "events",
        title="Yoga",
        starts_at="2027-03-25T18:00:00Z",  # 18:00 in London (GMT)
        ends_at="2027-03-25T19:00:00Z",
        timezone="Europe/London",
        recurrence_rule="FREQ=WEEKLY;COUNT=2",
    )
    body = calendar(api, start="2027-03-01T00:00:00Z", end="2027-04-30T00:00:00Z")
    assert [o["starts_at"] for o in body["occurrences"]] == [
        "2027-03-25T18:00:00Z",
        "2027-04-01T17:00:00Z",  # still 18:00 local, now BST
    ]


def test_calendar_range_validation(api):
    for params in [
        {"start": "2026-12-02T00:00:00Z", "end": "2026-12-01T00:00:00Z"},
        {"start": "2026-01-01T00:00:00Z", "end": "2027-06-01T00:00:00Z"},
        {"start": "2026-12-01T00:00:00", "end": "2026-12-02T00:00:00Z"},
    ]:
        assert api.get("/api/calendar", params=params).status_code == 422, params
    assert api.get("/api/calendar").status_code == 422


def test_calendar_caps_occurrences(api, monkeypatch):
    from app.services import calendar as cal

    monkeypatch.setattr(cal, "MAX_OCCURRENCES", 5)
    create(
        api, "events", title="Daily", starts_at="2026-12-01T08:00:00Z", recurrence_rule="FREQ=DAILY"
    )
    body = calendar(api)
    assert len(body["occurrences"]) == 5
    assert body["truncated"] is True
