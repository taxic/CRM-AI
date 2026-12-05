"""Phase 6: reminders, the inbox, automations, approvals and the worker.

The worker's jobs are run directly with a fixed clock (no waiting for the
scheduler), against a real PostgreSQL. The chat model is scripted.
"""

import asyncio
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import func, select

from app.db.session import Database
from app.llm.capabilities import CapabilityCache
from app.models import JobRun, Reminder
from app.models.enums import JobStatus
from app.worker.jobs import Jobs
from app.worker.service import Worker

from .conftest import FakeOllama, _truncate_all, make_settings
from .scripted_model import ScriptedModel, answer, call

pytestmark = pytest.mark.usefixtures("migrated_db")

MODEL = "llama3.2:3b"
# Far enough ahead that anything the API stamps with the real time is "before".
NOW = datetime(2030, 3, 4, 10, 0, tzinfo=UTC)  # a Monday


def iso(dt: datetime) -> str:
    return dt.isoformat().replace("+00:00", "Z")


def ok(response, code=200):
    assert response.status_code == code, response.text
    return response.json()


class Env:
    """A test client plus a way to run worker jobs at a chosen time."""

    def __init__(self, client, settings, ollama, model):
        self.client = client
        self.settings = settings
        self.ollama = ollama
        self.model = model

    def jobs(self, db: Database, now: datetime) -> Jobs:
        return Jobs(self.settings, db, self.ollama.provider(), CapabilityCache(), lambda: now)

    def run(self, job: str, now: datetime = NOW):
        async def go():
            db = Database(self.settings)
            try:
                return await getattr(self.jobs(db, now), job)()
            finally:
                await db.dispose()

        return asyncio.run(go())

    def query(self, stmt):
        async def go():
            db = Database(self.settings)
            try:
                async with db.sessionmaker() as session:
                    return list(await session.scalars(stmt))
            finally:
                await db.dispose()

        return asyncio.run(go())

    # API shortcuts
    def get(self, path, **params):
        return ok(self.client.get(path, params=params))

    def post(self, path, body=None, code=200):
        return ok(self.client.post(path, json=body), code)

    def inbox(self, view="active"):
        return self.get("/api/notifications", view=view)["items"]


@pytest.fixture
def env(make_client, migrated_db):
    asyncio.run(_truncate_all(migrated_db))

    def _make(script=(), *, ollama_down=False, **overrides):
        model = ScriptedModel(script)
        ollama = FakeOllama(
            models=[MODEL, "nomic-embed-text:latest"],
            capabilities={MODEL: ["completion", "tools"], "nomic-embed-text": ["embedding"]},
            chat=model,
            down=ollama_down,
        )
        settings = make_settings(job_retry_base_seconds=0, **overrides)
        client = make_client(settings=settings, ollama=ollama)
        return Env(client, settings, ollama, model)

    return _make


def make_task(e: Env, **body):
    return e.post("/api/tasks", body, 201)


def reminders_for(e: Env, entity_id):
    return e.get("/api/reminders", entity_id=entity_id)["items"]


# --- automatic reminders ---------------------------------------------------------------


def test_task_reminder_is_planned_sent_once_and_linked(env):
    e = env()
    task = make_task(e, title="Send invoice", due_at=iso(NOW + timedelta(hours=3)))

    assert e.run("reminders") == "Reminders: 1 planned"
    [r] = reminders_for(e, task["id"])
    assert r["source"] == "auto" and r["status"] == "scheduled" and r["origin"] == "system"
    assert r["remind_at"] == iso(NOW + timedelta(hours=2))  # 60 minutes before by default
    assert e.inbox() == []

    later = NOW + timedelta(hours=2, minutes=1)
    assert e.run("reminders", later) == "Reminders: 1 sent"
    [n] = e.inbox()
    assert n["kind"] == "reminder" and n["title"] == "Send invoice"
    assert n["body"] == "Due today at 13:00."
    assert n["entity_type"] == "task" and n["entity_id"] == task["id"]
    assert reminders_for(e, task["id"])[0]["status"] == "sent"

    # Nothing more to do on the next tick: not planned again, not sent twice.
    assert e.run("reminders", later + timedelta(minutes=1)) is None
    assert len(e.inbox()) == 1


def test_rescheduling_or_completing_a_task_moves_or_drops_its_reminder(env):
    e = env()
    task = make_task(e, title="Call Ana", due_at=iso(NOW + timedelta(hours=3)))
    e.run("reminders")

    ok(e.client.patch(f"/api/tasks/{task['id']}", json={"due_at": iso(NOW + timedelta(hours=5))}))
    assert e.run("reminders") == "Reminders: 1 planned, 1 dropped"
    [r] = reminders_for(e, task["id"])
    assert r["occurrence_at"] == iso(NOW + timedelta(hours=5))

    ok(e.client.patch(f"/api/tasks/{task['id']}", json={"status": "done"}))
    assert e.run("reminders") == "Reminders: 1 dropped"
    assert reminders_for(e, task["id"]) == []


def test_reminder_is_checked_again_before_it_fires(env):
    e = env()
    task = make_task(e, title="Pay rent", due_at=iso(NOW + timedelta(minutes=30)))
    e.run("reminders", NOW - timedelta(hours=2))  # planned for NOW - 30 minutes
    ok(e.client.patch(f"/api/tasks/{task['id']}", json={"status": "done"}))
    # Fire step alone (the planner would delete it first): cancelled, not sent.
    asyncio.run(_fire_only(e, NOW))
    assert e.inbox() == []
    assert reminders_for(e, task["id"])[0]["status"] == "cancelled"


async def _fire_only(e: Env, now):
    from app.services.reminders import TickResult, fire_due

    db = Database(e.settings)
    try:
        async with db.sessionmaker() as session:
            await fire_due(session, e.settings, now, TickResult())
            await session.commit()
    finally:
        await db.dispose()


def test_late_reminders_are_dropped_not_sent(env):
    e = env()
    make_task(e, title="Standup notes", due_at=iso(NOW + timedelta(hours=1, minutes=30)))
    e.run("reminders")
    # The worker was down until well after the task was due.
    assert e.run("reminders", NOW + timedelta(hours=3)) == "Reminders: 1 skipped"
    assert e.inbox() == []


def test_date_only_tasks_are_reminded_in_the_morning(env):
    e = env(default_timezone="Europe/Madrid")
    # "Due on 5 March" is stored as 23:59 Madrid time (UTC+1 in March).
    task = make_task(e, title="Renew passport", due_at="2030-03-05T22:59:00Z")
    e.run("reminders")
    [r] = reminders_for(e, task["id"])
    assert r["remind_at"] == "2030-03-05T07:00:00Z"  # 08:00 Madrid
    e.run("reminders", datetime(2030, 3, 5, 7, 1, tzinfo=UTC))
    [n] = e.inbox()
    assert n["body"] == "Due today."


def test_repeating_event_gets_a_reminder_per_occurrence(env):
    e = env(default_timezone="Europe/London")
    event = e.post(
        "/api/events",
        {
            "title": "Standup",
            "location": "Room 2",
            "starts_at": "2030-03-01T09:00:00Z",
            "ends_at": "2030-03-01T09:15:00Z",
            "timezone": "Europe/London",
            "recurrence_rule": "FREQ=DAILY",
        },
        201,
    )
    e.run("reminders")  # window: now-10min .. now+48h -> 5th and 6th March at 09:00
    rs = reminders_for(e, event["id"])
    assert [r["occurrence_at"] for r in rs] == ["2030-03-05T09:00:00Z", "2030-03-06T09:00:00Z"]
    assert rs[0]["remind_at"] == "2030-03-05T08:45:00Z"  # 15 minutes before

    e.run("reminders", datetime(2030, 3, 5, 8, 46, tzinfo=UTC))
    [n] = e.inbox()
    assert n["title"] == "Standup" and n["body"] == "Starts today at 09:00 at Room 2."


def test_cancelled_automatic_reminder_stays_cancelled(env):
    e = env()
    task = make_task(e, title="Water plants", due_at=iso(NOW + timedelta(hours=4)))
    e.run("reminders")
    [r] = reminders_for(e, task["id"])
    cancelled = ok(e.client.patch(f"/api/reminders/{r['id']}", json={"status": "cancelled"}))
    assert cancelled["status"] == "cancelled"
    e.run("reminders", NOW + timedelta(hours=3, minutes=30))
    assert e.inbox() == []
    assert [x["status"] for x in reminders_for(e, task["id"])] == ["cancelled"]

    # Automatic reminders follow their task: no editing the time, no deleting.
    r2 = e.client.patch(f"/api/reminders/{r['id']}", json={"remind_at": iso(NOW)})
    assert r2.status_code == 422 and "follow their task" in r2.json()["error"]["message"]
    assert e.client.delete(f"/api/reminders/{r['id']}").status_code == 422


def test_automatic_reminders_can_be_turned_off(env):
    e = env(reminders_auto=False)
    make_task(e, title="x", due_at=iso(NOW + timedelta(hours=2)))
    assert e.run("reminders") is None
    assert e.get("/api/reminders")["total"] == 0


# --- custom reminders and the inbox -------------------------------------------------------


def test_custom_reminder_crud_fire_and_audit(env):
    e = env()
    task = make_task(e, title="Book flights")
    bad = e.client.post("/api/reminders", json={"remind_at": iso(NOW)})
    assert bad.status_code == 422 and "title is required" in bad.text
    missing = e.client.post(
        "/api/reminders",
        json={
            "remind_at": iso(NOW),
            "entity_type": "task",
            "entity_id": "00000000-0000-0000-0000-000000000000",
        },
    )
    assert missing.status_code == 422

    r = e.post(
        "/api/reminders",
        {
            "remind_at": iso(NOW + timedelta(hours=1)),
            "entity_type": "task",
            "entity_id": task["id"],
            "note": "Check the cheaper airport too",
        },
        201,
    )
    assert r["title"] == "Book flights" and r["source"] == "custom" and r["origin"] == "user"
    r = ok(e.client.patch(f"/api/reminders/{r['id']}", json={"remind_at": iso(NOW)}))
    assert e.run("reminders") == "Reminders: 1 sent"
    [n] = e.inbox()
    assert n["title"] == "Book flights" and n["body"] == "Check the cheaper airport too"

    other = e.post("/api/reminders", {"remind_at": iso(NOW), "title": "Stretch"}, 201)
    assert e.client.delete(f"/api/reminders/{other['id']}").status_code == 204
    log = e.get("/api/activity", entity_id=r["id"])["items"]
    assert [x["action"] for x in log] == ["updated", "created"]


def test_inbox_read_dismiss_snooze_and_count(env):
    e = env()
    for title in ("One", "Two", "Three"):
        e.post("/api/reminders", {"remind_at": iso(NOW), "title": title}, 201)
    e.run("reminders")
    assert e.get("/api/notifications/count") == {"unread": 3, "pending_approvals": 0}
    one, two, three = sorted(e.inbox(), key=lambda n: n["title"])[::-1][0:3]  # Two, Three, One

    assert e.post(f"/api/notifications/{one['id']}/read")["status"] == "read"
    assert e.post(f"/api/notifications/{two['id']}/dismiss")["status"] == "dismissed"
    snoozed = e.post(f"/api/notifications/{three['id']}/snooze", {"minutes": 60})
    assert snoozed["status"] == "unread" and snoozed["snoozed_until"]

    assert [n["id"] for n in e.inbox()] == [one["id"]]
    assert [n["id"] for n in e.inbox("snoozed")] == [three["id"]]
    assert [n["id"] for n in e.inbox("dismissed")] == [two["id"]]
    assert e.get("/api/notifications/count")["unread"] == 0

    past = e.client.post(
        f"/api/notifications/{one['id']}/snooze", json={"until": iso(NOW - timedelta(days=4000))}
    )
    assert past.status_code == 422
    e.post(f"/api/notifications/{one['id']}/unread")
    assert e.post("/api/notifications/read-all") == {"updated": 1}


# --- automations ---------------------------------------------------------------------------


def test_automation_crud_schedule_and_run_now(env):
    e = env()
    a = e.post(
        "/api/automations",
        {
            "name": "Morning check",
            "schedule": "daily",
            "time_of_day": "8:00",
            "weekdays": [0, 1, 2, 3, 4],
            "timezone": "Europe/London",
            "action": "notify",
            "message": "Look at today's tasks",
        },
        201,
    )
    assert a["time_of_day"] == "08:00" and a["schedule_text"] == "Weekdays at 08:00"
    assert a["next_run_at"] is not None and a["enabled"] is True

    off = ok(e.client.patch(f"/api/automations/{a['id']}", json={"enabled": False}))
    assert off["next_run_at"] is None
    bad = e.client.patch(f"/api/automations/{a['id']}", json={"schedule": "interval"})
    assert bad.status_code == 422 and "interval_minutes" in bad.text

    queued = e.post(f"/api/automations/{a['id']}/run")
    assert queued["next_run_at"] is not None
    assert e.run("automations") is None
    [n] = e.inbox()
    assert n["kind"] == "automation" and n["title"] == "Morning check"
    assert n["body"] == "Look at today's tasks" and n["automation_id"] == a["id"]

    done = e.get(f"/api/automations/{a['id']}")
    assert done["last_status"] == "succeeded" and done["last_run_at"] == iso(NOW)
    assert done["next_run_at"] is None  # switched off: ran once because it was asked to
    [run] = e.get(f"/api/automations/{a['id']}/runs")["items"]
    assert run["status"] == "succeeded" and run["summary"] == "Posted the message to the inbox"

    assert e.client.delete(f"/api/automations/{a['id']}").status_code == 204
    assert e.get("/api/worker/runs", job="automation")["items"][0]["automation_id"] is None


def test_interval_automation_reschedules_itself(env):
    e = env()
    a = e.post(
        "/api/automations",
        {
            "name": "Ping",
            "schedule": "interval",
            "interval_minutes": 30,
            "action": "notify",
            "message": "ping",
        },
        201,
    )
    e.post(f"/api/automations/{a['id']}/run")
    e.run("automations")
    assert e.get(f"/api/automations/{a['id']}")["next_run_at"] == iso(NOW + timedelta(minutes=30))
    # Not due yet: nothing happens.
    e.run("automations", NOW + timedelta(minutes=29))
    assert len(e.inbox()) == 1
    e.run("automations", NOW + timedelta(minutes=30))
    assert len(e.inbox()) == 2


def assistant_automation(e: Env, prompt="Create a task to review the budget"):
    a = e.post(
        "/api/automations",
        {
            "name": "Budget",
            "schedule": "daily",
            "time_of_day": "09:00",
            "timezone": "UTC",
            "action": "assistant",
            "message": prompt,
        },
        201,
    )
    e.post(f"/api/automations/{a['id']}/run")
    return a


def test_unattended_assistant_writes_wait_for_approval(env):
    e = env(
        [
            call("create_task", title="Review the budget", due="2030-03-08", priority="high"),
            answer("I proposed a task to review the budget; it is waiting for your approval."),
        ]
    )
    a = assistant_automation(e)
    e.run("automations")

    assert e.get("/api/tasks")["total"] == 0  # nothing created yet
    [approval] = e.get("/api/approvals")["items"]
    assert approval["status"] == "pending" and approval["tool"] == "create_task"
    assert approval["summary"] == "Create task 'Review the budget', due 2030-03-08 23:59 Fri"
    assert approval["automation_id"] == a["id"]

    items = {n["kind"]: n for n in e.inbox()}
    assert items["approval"]["approval_id"] == approval["id"]
    assert items["approval"]["title"].startswith("Approve? Create task")
    assert items["automation"]["body"].endswith("1 proposed change is waiting for your approval.")
    assert items["automation"]["conversation_id"]
    assert e.get("/api/notifications/count")["pending_approvals"] == 1

    # The model was told it runs unattended and that writes need approval.
    system = e.model.agent_requests[0]["messages"][0]["content"]
    assert "scheduled run" in system and "waiting_for_approval" in system

    [run] = e.get(f"/api/automations/{a['id']}/runs")["items"]
    assert run["summary"] == "Assistant answered, 1 waiting for approval"

    done = e.post(f"/api/approvals/{approval['id']}/approve")
    assert done["status"] == "approved" and done["entity_type"] == "task"
    task = e.get(f"/api/tasks/{done['entity_id']}")
    assert task["title"] == "Review the budget" and task["origin"] == "assistant"
    assert task["priority"] == "high"
    # Decided: no longer pending, its inbox item is read, cannot be decided twice.
    assert e.get("/api/notifications/count") == {"unread": 1, "pending_approvals": 0}
    again = e.client.post(f"/api/approvals/{approval['id']}/reject")
    assert again.status_code == 409


def test_rejected_and_failed_approvals(env):
    e = env(
        [
            call("create_task", title="One"),
            call("create_task", title="Two"),
            answer("Proposed two tasks."),
        ],
        assistant_approval="always",
    )
    reply = ok(e.client.post("/api/assistant/chat", json={"message": "two tasks please"}))
    assert [a["approval_id"] is not None for a in reply["actions"]] == [True, True]
    assert all(
        a["summary"].startswith("Waiting for approval: Create task") for a in reply["actions"]
    )
    first, second = sorted(e.get("/api/approvals")["items"], key=lambda x: x["summary"])
    assert first["conversation_id"] == reply["conversation_id"]

    assert e.post(f"/api/approvals/{first['id']}/reject")["status"] == "rejected"
    assert e.get("/api/tasks")["total"] == 0
    approved = e.post(f"/api/approvals/{second['id']}/approve")
    assert approved["status"] == "approved"
    assert [t["title"] for t in e.get("/api/tasks")["items"]] == ["Two"]
    assert e.get("/api/approvals", status="rejected")["total"] == 1


def test_held_write_is_still_checked(env):
    e = env(
        [
            call("update_task", task_id="abcdef12", status="done"),
            answer("I could not find that task."),
        ],
        assistant_approval="always",
    )
    reply = ok(e.client.post("/api/assistant/chat", json={"message": "finish it"}))
    [action] = reply["actions"]
    assert action["ok"] is False and action["approval_id"] is None
    assert e.get("/api/approvals")["total"] == 0


def test_approval_fails_cleanly_if_the_record_is_gone(env):
    e = env(assistant_approval="always")
    task = make_task(e, title="Old task")
    e.model.script = [call("update_task", task_id=task["id"], status="done"), answer("Queued.")]
    ok(e.client.post("/api/assistant/chat", json={"message": "close the old task"}))
    [approval] = e.get("/api/approvals")["items"]
    assert approval["summary"] == "Update task 'Old task' (status)"
    assert e.client.delete(f"/api/tasks/{task['id']}").status_code == 204
    failed = e.post(f"/api/approvals/{approval['id']}/approve")
    assert failed["status"] == "failed" and "not found" in failed["error"]


def test_chat_writes_stay_automatic_by_default(env):
    e = env([call("create_task", title="Direct"), answer("Done.")])
    reply = ok(e.client.post("/api/assistant/chat", json={"message": "add Direct"}))
    assert reply["actions"][0]["approval_id"] is None
    assert e.get("/api/tasks")["total"] == 1 and e.get("/api/approvals")["total"] == 0


def test_failed_automation_is_retried_then_reported(env):
    e = env(ollama_down=True, job_max_attempts=3)
    a = assistant_automation(e)

    e.run("automations")
    state = e.get(f"/api/automations/{a['id']}")
    assert state["last_status"] == "retrying" and state["retry_count"] == 1
    assert "Cannot reach Ollama" in state["last_error"]
    assert state["next_run_at"] == iso(NOW)  # JOB_RETRY_BASE_SECONDS=0 in tests

    e.run("automations")
    e.run("automations")
    state = e.get(f"/api/automations/{a['id']}")
    assert state["last_status"] == "failed" and state["retry_count"] == 0
    assert state["next_run_at"] == "2030-03-05T09:00:00Z"  # back on its schedule
    runs = e.get(f"/api/automations/{a['id']}/runs")["items"]
    assert [(r["attempt"], r["status"]) for r in runs] == [
        (3, "failed"),
        (2, "retrying"),
        (1, "retrying"),
    ]
    [n] = e.inbox()
    assert n["kind"] == "system" and n["title"] == "Automation 'Budget' failed"
    assert "3 times in a row" in n["body"]


# --- assistant reminder tools -----------------------------------------------------------------


def test_assistant_sets_and_lists_reminders(env):
    e = env(
        [
            call("create_reminder", when="2031-01-10T09:30", title="Call the bank"),
            answer("I'll remind you on 10 January at 09:30."),
            call("list_reminders"),
            answer("You have one reminder."),
        ]
    )
    reply = ok(
        e.client.post(
            "/api/assistant/chat",
            json={"message": "remind me to call the bank", "timezone": "Europe/Madrid"},
        )
    )
    [action] = reply["actions"]
    assert action["ok"] and action["summary"] == (
        "Scheduled reminder 'Call the bank' for 2031-01-10 09:30 Fri"
    )
    [r] = e.get("/api/reminders")["items"]
    assert r["remind_at"] == "2031-01-10T08:30:00Z" and r["origin"] == "assistant"

    ok(e.client.post("/api/assistant/chat", json={"message": "what reminders do I have?"}))
    tool_result = e.model.agent_requests[-1]["messages"][-1]["content"]
    assert "Call the bank" in tool_result


def test_assistant_cannot_remind_in_the_past(env):
    e = env([call("create_reminder", when="2020-01-01T09:00", title="Too late"), answer("Sorry.")])
    reply = ok(e.client.post("/api/assistant/chat", json={"message": "remind me"}))
    assert reply["actions"][0]["ok"] is False
    assert "in the past" in reply["actions"][0]["summary"]


# --- worker -------------------------------------------------------------------------------------


def test_background_indexer_embeds_new_records(env):
    e = env(model_embedding="nomic-embed-text")
    e.post("/api/memories", {"content": "Ana prefers calls to emails"}, 201)
    make_task(e, title="Dentist appointment")
    assert e.run("index") == "Indexed 2 records"
    assert e.run("index") is None
    assert e.get("/api/search/status")["pending"] == 0


def test_indexer_does_nothing_without_an_embedding_model(env):
    e = env(model_embedding=None)
    make_task(e, title="x")
    assert e.run("index") is None


def test_run_job_records_retries_and_success(env):
    e = env(job_max_attempts=3)
    calls = []

    async def flaky():
        calls.append(1)
        if len(calls) < 3:
            raise RuntimeError("database hiccup")
        return "did the thing"

    async def quiet():
        return None

    async def go():
        db = Database(e.settings)
        slept = []

        async def fake_sleep(seconds):
            slept.append(seconds)

        worker = Worker(e.settings, db, e.ollama.provider(), clock=lambda: NOW, sleep=fake_sleep)
        try:
            await worker.run_job("flaky", flaky)
            await worker.run_job("quiet", quiet)  # idle runs are not recorded
        finally:
            await db.dispose()
        return slept

    assert asyncio.run(go()) == [0, 0]
    runs = e.get("/api/worker/runs")["items"]
    assert sorted((r["attempt"], r["status"], r["error"] or r["summary"]) for r in runs) == [
        (1, "retrying", "RuntimeError: database hiccup"),
        (2, "retrying", "RuntimeError: database hiccup"),
        (3, "succeeded", "did the thing"),
    ]


def test_only_one_worker_is_active(env):
    e = env()

    async def go():
        db1, db2 = Database(e.settings), Database(e.settings)
        w1 = Worker(e.settings, db1, e.ollama.provider())
        w2 = Worker(e.settings, db2, e.ollama.provider())
        try:
            assert await w1.try_acquire() is True
            assert await w2.try_acquire() is False
            assert await w1.lock_alive() is True
            await w1.release()
            assert await w2.try_acquire() is True
            await w2.release()
        finally:
            await db1.dispose()
            await db2.dispose()

    asyncio.run(go())


def test_worker_runs_jobs_and_reports_heartbeat(env):
    e = env(worker_tick_seconds=5)
    assert e.get("/api/worker")["status"] == "not_running"
    assert e.get("/api/status")["worker"]["status"] == "not_running"
    e.post("/api/reminders", {"remind_at": iso(datetime.now(UTC)), "title": "Now"}, 201)

    async def go():
        db = Database(e.settings)
        worker = Worker(e.settings, db, e.ollama.provider())
        worker.start()
        try:
            for _ in range(60):  # up to 6 s
                await asyncio.sleep(0.1)
                count = await _count_notifications(db)
                if worker.active and count:
                    break
            assert worker.active
        finally:
            await worker.stop()
            await db.dispose()
        assert not worker.active

    asyncio.run(go())
    status = e.get("/api/worker")
    assert status["status"] == "ok" and status["jobs"] == [
        "reminders",
        "automations",
        "integrations",
        "agent-runs",
        "housekeeping",
        "follow-ups",
        "search-index",
    ]
    assert [n["title"] for n in e.inbox()] == ["Now"]
    assert e.query(select(func.count(Reminder.id)).where(Reminder.status == "sent")) == [1]


async def _count_notifications(db):
    from app.models import Notification

    async with db.sessionmaker() as session:
        return (await session.execute(select(func.count(Notification.id)))).scalar_one()


def test_housekeeping_prunes_old_runs(env):
    e = env(job_history_days=7)

    async def seed():
        db = Database(e.settings)
        try:
            async with db.sessionmaker() as session:
                for days in (1, 10):
                    session.add(
                        JobRun(
                            job="reminders",
                            started_at=NOW - timedelta(days=days),
                            status=JobStatus.succeeded,
                        )
                    )
                await session.commit()
        finally:
            await db.dispose()

    asyncio.run(seed())
    assert e.run("housekeeping") == "Removed 1 old job runs"
    assert e.get("/api/worker/runs")["total"] == 1
