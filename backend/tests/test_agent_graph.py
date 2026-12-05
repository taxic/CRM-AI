"""Phase 8: the assistant as a LangGraph graph that pauses for approvals and
continues afterwards. Real PostgreSQL, scripted model, worker jobs run directly."""

import re

from sqlalchemy import func, select

from app.models import AgentCheckpoint, AgentRun

from .scripted_model import answer, call
from .test_automation import env  # noqa: F401 - fixture

NOTE = "I proposed a task to plan the offsite; I'll set its reminder once you approve."


def chat(e, message):
    r = e.client.post("/api/assistant/chat", json={"message": message, "timezone": "UTC"})
    assert r.status_code == 200, r.text
    return r.json()


def remind_about_approved_task(body):
    """The model reads the approval update and uses the new task's id."""
    update = body["messages"][-1]["content"]
    assert update.startswith("Approval update.")
    assert "Approved and done: Create task 'Plan the offsite'" in update
    task_id = re.search(r"task id ([0-9a-f-]{36})", update).group(1)
    return call("create_reminder", task_id=task_id, when="2030-03-10T09:00", note="Offsite")


def test_run_pauses_for_approval_and_continues_with_the_next_step(env):  # noqa: F811
    e = env(
        [
            call("create_task", title="Plan the offsite", due="2030-03-20"),
            answer(NOTE),
            remind_about_approved_task,
            answer("The task is created; I proposed a reminder for 10 March, 09:00."),
            answer("OK, no reminder then. The task stays."),
        ],
        assistant_approval="always",
    )
    reply = chat(e, "Plan the offsite and remind me about it on 10 March at 9")
    assert reply["reply"] == NOTE
    assert reply["waiting_for_approval"] is True and reply["run_id"]
    [run] = e.query(select(AgentRun))
    assert run.status == "waiting"
    assert e.query(select(func.count()).select_from(AgentCheckpoint))[0] > 0

    # Nothing to resume while the approval is pending.
    assert e.run("agent_runs") is None

    [first] = e.get("/api/approvals")["items"]
    assert first["summary"].startswith("Create task 'Plan the offsite'")
    e.post(f"/api/approvals/{first['id']}/approve")
    assert e.run("agent_runs") == "Continued 1 assistant run"

    # The continuation proposed the reminder for the new task (held again).
    [second] = e.get("/api/approvals")["items"]
    assert second["tool"] == "create_reminder"
    [run] = e.query(select(AgentRun))
    assert run.status == "waiting" and run.resumes == 1
    [note] = [n for n in e.inbox() if n["kind"] == "assistant"]
    assert (
        note["title"]
        == "Assistant continued: Plan the offsite and remind me about it on 10 March at 9"
    )
    assert note["body"].startswith("The task is created")
    assert note["body"].endswith("waiting for your approval.")

    e.post(f"/api/approvals/{second['id']}/reject")
    assert e.run("agent_runs") == "Continued 1 assistant run"
    [run] = e.query(select(AgentRun))
    assert run.status == "done" and run.resumes == 2
    # A finished run's graph state is removed.
    assert e.query(select(func.count()).select_from(AgentCheckpoint)) == [0]
    assert "Rejected by the user" in e.model.agent_requests[-1]["messages"][-1]["content"]

    # The whole exchange is one conversation, in order.
    convo = e.get(f"/api/assistant/conversations/{reply['conversation_id']}")
    texts = [(m["role"], m["tool_name"], m["content"][:30]) for m in convo["messages"]]
    assert [t[:2] for t in texts] == [
        ("user", None),
        ("assistant", None),  # call
        ("tool", "create_task"),
        ("assistant", None),  # NOTE
        ("tool", "approval_update"),
        ("assistant", None),  # call
        ("tool", "create_reminder"),
        ("assistant", None),
        ("tool", "approval_update"),
        ("assistant", None),
    ]
    assert texts[-1][2].startswith("OK, no reminder")
    assert e.get("/api/tasks")["total"] == 1
    assert e.get("/api/reminders")["total"] == 0


def test_runs_without_held_changes_finish_at_once(env):  # noqa: F811
    e = env([call("create_task", title="Call Ana"), answer("Done.")])
    reply = chat(e, "Add a task to call Ana")
    assert reply["waiting_for_approval"] is False and reply["finished"] is True
    [run] = e.query(select(AgentRun))
    assert run.status == "done"
    assert e.query(select(func.count()).select_from(AgentCheckpoint)) == [0]


def test_failed_resume_is_retried_then_given_up(env):  # noqa: F811
    e = env(
        [call("create_task", title="Plan"), answer("Proposed.")],
        assistant_approval="always",
        job_max_attempts=2,
    )
    chat(e, "Plan it")
    [a] = e.get("/api/approvals")["items"]
    e.post(f"/api/approvals/{a['id']}/approve")
    # The script is empty now: the model call fails.
    assert e.run("agent_runs") is None
    [run] = e.query(select(AgentRun))
    assert run.status == "waiting" and run.failures == 1
    e.run("agent_runs")
    [run] = e.query(select(AgentRun))
    assert run.status == "failed"
    assert any(n["title"].startswith("The assistant could not continue") for n in e.inbox())
    assert e.get("/api/tasks")["total"] == 1  # the approved change itself stands
