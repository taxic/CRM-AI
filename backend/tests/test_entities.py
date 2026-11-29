"""Core data model through the API, against a real PostgreSQL."""

import uuid

import pytest

pytestmark = pytest.mark.usefixtures("migrated_db")

T0 = "2026-12-01T09:00:00Z"
T1 = "2026-12-01T10:00:00Z"
T2 = "2026-12-02T09:00:00Z"


def create(api, path, **body):
    r = api.post(f"/api/{path}", json=body)
    assert r.status_code == 201, r.text
    return r.json()


def activity_for(api, entity_type, entity_id):
    r = api.get("/api/activity", params={"entity_type": entity_type, "entity_id": entity_id})
    assert r.status_code == 200, r.text
    return r.json()["items"]


# --- People ---------------------------------------------------------------


def test_person_crud_and_search(api):
    ana = create(api, "people", name="  Ana Lima ", email="ana@example.com", organization="Acme")
    assert ana["name"] == "Ana Lima"
    assert ana["status"] == "active"
    assert ana["origin"] == "user"
    assert ana["source_id"] is None
    create(api, "people", name="Ben Ortiz")

    r = api.get("/api/people", params={"q": "acme"})
    assert [p["name"] for p in r.json()["items"]] == ["Ana Lima"]

    r = api.patch(f"/api/people/{ana['id']}", json={"job_title": "CTO", "phone": None})
    assert r.status_code == 200
    assert r.json()["job_title"] == "CTO"
    assert r.json()["updated_at"] >= ana["updated_at"]

    assert api.delete(f"/api/people/{ana['id']}").status_code == 204
    r = api.get(f"/api/people/{ana['id']}")
    assert r.status_code == 404
    assert r.json()["error"]["code"] == "not_found"


def test_person_validation(api):
    r = api.post("/api/people", json={"name": "X", "email": "not-an-email"})
    assert r.status_code == 422
    assert r.json()["error"]["code"] == "validation_error"
    assert api.post("/api/people", json={"name": "   "}).status_code == 422
    assert api.post("/api/people", json={"name": "X", "unknown": 1}).status_code == 422
    p = create(api, "people", name="X")
    assert api.patch(f"/api/people/{p['id']}", json={"name": None}).status_code == 422


def test_search_escapes_wildcards(api):
    create(api, "people", name="100% Ana")
    create(api, "people", name="Ben")
    r = api.get("/api/people", params={"q": "%"})
    assert [p["name"] for p in r.json()["items"]] == ["100% Ana"]


def test_pagination(api):
    for i in range(5):
        create(api, "people", name=f"Person {i}")
    r = api.get("/api/people", params={"limit": 2, "offset": 2}).json()
    assert r["total"] == 5
    assert [p["name"] for p in r["items"]] == ["Person 2", "Person 3"]
    assert api.get("/api/people", params={"limit": 0}).status_code == 422


# --- Projects and tasks -----------------------------------------------------


def test_project_completion_timestamp_and_dates(api):
    p = create(api, "projects", name="Launch")
    assert p["completed_at"] is None
    done = api.patch(f"/api/projects/{p['id']}", json={"status": "completed"}).json()
    assert done["completed_at"] is not None
    r = api.patch(
        f"/api/projects/{p['id']}", json={"start_date": "2026-12-10", "target_date": "2026-12-01"}
    )
    assert r.status_code == 422
    assert r.json()["error"]["code"] == "invalid_data"


def test_task_lifecycle(api):
    project = create(api, "projects", name="Website")
    task = create(
        api, "tasks", title="Write copy", project_id=project["id"], due_at=T0, priority="high"
    )
    assert task["status"] == "todo"
    assert task["completed_at"] is None
    assert task["due_at"].startswith("2026-12-01T09:00:00")

    done = api.patch(f"/api/tasks/{task['id']}", json={"status": "done"}).json()
    assert done["completed_at"] is not None
    # Editing another field keeps the completion time.
    again = api.patch(f"/api/tasks/{task['id']}", json={"title": "Write site copy"}).json()
    assert again["completed_at"] == done["completed_at"]
    reopened = api.patch(f"/api/tasks/{task['id']}", json={"status": "todo"}).json()
    assert reopened["completed_at"] is None


def test_task_created_done_is_stamped(api):
    assert create(api, "tasks", title="Already done", status="done")["completed_at"]


def test_task_rejects_unknown_project_and_naive_datetime(api):
    r = api.post("/api/tasks", json={"title": "x", "project_id": str(uuid.uuid4())})
    assert r.status_code == 422
    assert r.json()["error"]["code"] == "invalid_data"
    assert "project_id" in r.json()["error"]["message"]
    r = api.post("/api/tasks", json={"title": "x", "due_at": "2026-12-01T09:00:00"})
    assert r.status_code == 422


def test_task_filters(api):
    project = create(api, "projects", name="P")
    create(api, "tasks", title="a", due_at=T0, project_id=project["id"])
    create(api, "tasks", title="b", due_at=T2, status="in_progress")
    create(api, "tasks", title="c", status="done")
    create(api, "tasks", title="d", priority="urgent")

    def titles(**params):
        r = api.get("/api/tasks", params=params)
        assert r.status_code == 200, r.text
        return [t["title"] for t in r.json()["items"]]

    assert titles(status=["todo", "in_progress"]) == ["a", "b", "d"]  # due first, undated last
    assert titles(due_before=T1) == ["a"]
    assert titles(due_after=T1) == ["b"]
    assert titles(project_id=project["id"]) == ["a"]
    assert titles(priority="urgent") == ["d"]


def test_deleting_project_detaches_its_tasks(api):
    project = create(api, "projects", name="Old")
    task = create(api, "tasks", title="t", project_id=project["id"])
    assert api.delete(f"/api/projects/{project['id']}").status_code == 204
    assert api.get(f"/api/tasks/{task['id']}").json()["project_id"] is None


# --- Events -----------------------------------------------------------------


def test_events_are_separate_from_tasks_and_validate_times(api):
    r = api.post("/api/events", json={"title": "Bad", "starts_at": T1, "ends_at": T0})
    assert r.status_code == 422
    event = create(api, "events", title="Standup", starts_at=T0, ends_at=T1)
    assert event["status"] == "confirmed"
    assert api.get("/api/tasks").json()["total"] == 0
    # The rule is checked on the merged state, not only the fields sent.
    r = api.patch(f"/api/events/{event['id']}", json={"ends_at": "2026-11-30T09:00:00Z"})
    assert r.status_code == 422
    assert r.json()["error"]["code"] == "invalid_data"


def test_event_attendees(api):
    ana = create(api, "people", name="Ana")
    ben = create(api, "people", name="Ben")
    event = create(
        api,
        "events",
        title="Review",
        starts_at=T0,
        attendees=[{"person_id": ana["id"], "response": "accepted"}],
    )
    assert event["attendees"] == [{"person_id": ana["id"], "response": "accepted"}]

    r = api.patch(
        f"/api/events/{event['id']}",
        json={
            "attendees": [
                {"person_id": ana["id"], "response": "declined"},
                {"person_id": ben["id"]},
            ]
        },
    )
    assert r.status_code == 200, r.text
    got = {a["person_id"]: a["response"] for a in r.json()["attendees"]}
    assert got == {ana["id"]: "declined", ben["id"]: "needs_action"}

    ids = [e["id"] for e in api.get("/api/events", params={"person_id": ben["id"]}).json()["items"]]
    assert ids == [event["id"]]

    # Unknown and duplicate attendees are rejected.
    bad = {"attendees": [{"person_id": str(uuid.uuid4())}]}
    assert api.patch(f"/api/events/{event['id']}", json=bad).status_code == 422
    dup = {"attendees": [{"person_id": ana["id"]}, {"person_id": ana["id"]}]}
    assert api.patch(f"/api/events/{event['id']}", json=dup).status_code == 422

    # Deleting a person removes them from events.
    api.delete(f"/api/people/{ben['id']}")
    attendees = api.get(f"/api/events/{event['id']}").json()["attendees"]
    assert [a["person_id"] for a in attendees] == [ana["id"]]


def test_event_window_filter(api):
    create(api, "events", title="early", starts_at="2026-12-01T08:00:00Z", ends_at=T0)
    create(api, "events", title="overlap", starts_at="2026-12-01T08:30:00Z", ends_at=T1)
    create(api, "events", title="later", starts_at=T2)
    r = api.get("/api/events", params={"window_start": "2026-12-01T09:30:00Z", "window_end": T2})
    assert [e["title"] for e in r.json()["items"]] == ["overlap"]


# --- Commitments and interactions -------------------------------------------


def test_commitments(api):
    ana = create(api, "people", name="Ana")
    c = create(api, "commitments", title="Send proposal", direction="outgoing", person_id=ana["id"])
    create(api, "commitments", title="Ana sends contract", direction="incoming")
    assert c["status"] == "open"

    out = api.get("/api/commitments", params={"direction": "outgoing"}).json()["items"]
    assert [x["title"] for x in out] == ["Send proposal"]

    done = api.patch(f"/api/commitments/{c['id']}", json={"status": "fulfilled"}).json()
    assert done["fulfilled_at"] is not None

    assert api.post("/api/commitments", json={"title": "x"}).status_code == 422  # no direction

    api.delete(f"/api/people/{ana['id']}")
    assert api.get(f"/api/commitments/{c['id']}").json()["person_id"] is None


def test_interactions_with_participants(api):
    ana = create(api, "people", name="Ana")
    ben = create(api, "people", name="Ben")
    i = create(
        api,
        "interactions",
        kind="email",
        direction="inbound",
        occurred_at=T0,
        title="Re: proposal",
        participants=[
            {"person_id": ana["id"], "role": "sender"},
            {"person_id": ben["id"], "role": "recipient"},
        ],
    )
    assert {p["role"] for p in i["participants"]} == {"sender", "recipient"}
    create(api, "interactions", kind="call", occurred_at=T2)

    with_ana = api.get("/api/interactions", params={"person_id": ana["id"]}).json()["items"]
    assert [x["id"] for x in with_ana] == [i["id"]]
    # Newest first.
    kinds = [x["kind"] for x in api.get("/api/interactions").json()["items"]]
    assert kinds == ["call", "email"]


# --- Provenance ---------------------------------------------------------------


def test_sources_are_idempotent_and_trace_records(api):
    body = {
        "kind": "email",
        "external_id": "<msg-1@example.com>",
        "title": "Re: proposal",
        "excerpt": "I'll send the proposal by Friday.",
        "metadata": {"from": "ana@example.com"},
    }
    r1 = api.post("/api/sources", json=body)
    assert r1.status_code == 201, r1.text
    r2 = api.post("/api/sources", json=body)
    assert r2.status_code == 200
    assert r2.json()["id"] == r1.json()["id"]
    source = r1.json()
    assert source["metadata"] == {"from": "ana@example.com"}

    c = create(
        api,
        "commitments",
        title="Send proposal by Friday",
        direction="outgoing",
        source_id=source["id"],
    )
    assert c["source_id"] == source["id"]

    detail = api.get(f"/api/sources/{source['id']}").json()
    assert detail["records"] == [
        {"entity_type": "commitment", "id": c["id"], "label": "Send proposal by Friday"}
    ]

    r = api.post("/api/tasks", json={"title": "x", "source_id": str(uuid.uuid4())})
    assert r.status_code == 422
    assert "source_id" in r.json()["error"]["message"]


def test_sources_cannot_be_edited_or_deleted(api):
    s = api.post("/api/sources", json={"kind": "note"}).json()
    assert api.patch(f"/api/sources/{s['id']}", json={"title": "x"}).status_code == 405
    assert api.delete(f"/api/sources/{s['id']}").status_code == 405


# --- Links --------------------------------------------------------------------


def test_links_between_entities(api):
    email = create(api, "interactions", kind="email", occurred_at=T0)
    task = create(api, "tasks", title="Reply to Ana")
    ana = create(api, "people", name="Ana")
    ben = create(api, "people", name="Ben")

    link = api.post(
        "/api/links",
        json={
            "from_type": "task",
            "from_id": task["id"],
            "to_type": "interaction",
            "to_id": email["id"],
            "relation": "derived_from",
        },
    )
    assert link.status_code == 201, link.text
    people_link = create(
        api,
        "links",
        from_type="person",
        from_id=ana["id"],
        to_type="person",
        to_id=ben["id"],
        relation="Reports_To",
    )
    assert people_link["relation"] == "reports_to"

    # Either end finds the link.
    for etype, eid in (("task", task["id"]), ("interaction", email["id"])):
        items = api.get("/api/links", params={"entity_type": etype, "entity_id": eid}).json()
        assert [x["id"] for x in items["items"]] == [link.json()["id"]]

    # Duplicates, self-links, bad relations and missing endpoints are rejected.
    body = {"from_type": "task", "from_id": task["id"], "to_type": "task", "to_id": task["id"]}
    assert api.post("/api/links", json=body).status_code == 422
    body = {
        "from_type": "task",
        "from_id": task["id"],
        "to_type": "person",
        "to_id": ana["id"],
        "relation": "has spaces",
    }
    assert api.post("/api/links", json=body).status_code == 422
    body = {"from_type": "task", "from_id": task["id"], "to_type": "person"}
    r = api.post("/api/links", json=body | {"to_id": str(uuid.uuid4())})
    assert r.status_code == 422
    assert r.json()["error"]["code"] == "invalid_data"

    # Deleting an entity removes its links.
    api.delete(f"/api/tasks/{task['id']}")
    assert api.get(f"/api/links/{link.json()['id']}").status_code == 404
    assert api.get("/api/links").json()["total"] == 1


def test_duplicate_link_is_conflict(api):
    a = create(api, "people", name="A")
    b = create(api, "people", name="B")
    body = {"from_type": "person", "from_id": a["id"], "to_type": "person", "to_id": b["id"]}
    assert api.post("/api/links", json=body).status_code == 201
    r = api.post("/api/links", json=body)
    assert r.status_code == 409
    assert r.json()["error"]["code"] == "conflict"
    assert "related_to" in api.get("/api/links/relations").json()


# --- Audit trail ----------------------------------------------------------------


def test_activity_log_records_every_change(api):
    task = create(api, "tasks", title="Plan")
    api.patch(f"/api/tasks/{task['id']}", json={"status": "done"})
    api.patch(f"/api/tasks/{task['id']}", json={"status": "done"})  # no-op: not logged
    api.delete(f"/api/tasks/{task['id']}")

    entries = activity_for(api, "task", task["id"])
    assert [e["action"] for e in entries] == ["deleted", "updated", "created"]
    assert all(e["actor"] == "user" for e in entries)
    created = entries[2]
    assert created["changes"]["title"] == "Plan"
    assert created["changes"]["origin"] == "user"
    updated = entries[1]
    assert updated["changes"]["status"] == ["todo", "done"]
    assert updated["changes"]["completed_at"][0] is None
    assert "completed_at" in updated["summary"] and "status" in updated["summary"]


def test_activity_records_child_changes(api):
    ana = create(api, "people", name="Ana")
    event = create(api, "events", title="1:1", starts_at=T0)
    api.patch(f"/api/events/{event['id']}", json={"attendees": [{"person_id": ana["id"]}]})
    update = activity_for(api, "event", event["id"])[0]
    assert update["changes"]["attendees"] == [[], [[ana["id"], "needs_action"]]]


# --- Service layer (the path the AI agent will use) -------------------------------


async def test_service_layer_records_assistant_actor(api, migrated_db):
    from app.core.config import Settings
    from app.db.session import Database
    from app.models.enums import Actor
    from app.schemas.entities import TaskCreate, TaskUpdate
    from app.services import entities as services

    db = Database(Settings(database_url=migrated_db, _env_file=None))
    try:
        async with db.sessionmaker() as session:
            task = await services.tasks.create(
                session, TaskCreate(title="Follow up with Ana"), Actor.assistant
            )
            await services.tasks.update(session, task.id, TaskUpdate(priority="high"), Actor.user)
            await session.commit()
    finally:
        await db.dispose()

    assert api.get(f"/api/tasks/{task.id}").json()["origin"] == "assistant"
    actors = [e["actor"] for e in activity_for(api, "task", str(task.id))]
    assert actors == ["user", "assistant"]
