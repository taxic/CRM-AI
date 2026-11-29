"""The assistant end to end through the API, with a scripted model and a real
PostgreSQL. What a real model would say is simulated; everything after the
model (tool validation, service calls, audit log, persistence) is real."""

import asyncio
from datetime import UTC, datetime, timedelta

import httpx
import pytest

from .conftest import FakeOllama, _truncate_all, make_settings
from .scripted_model import ScriptedModel, answer, call, json_answer, json_call, unsupported

pytestmark = pytest.mark.usefixtures("migrated_db")

MODEL = "llama3.2:3b"


@pytest.fixture
def assistant(make_client, migrated_db):
    """Returns (client, scripted model) on an empty database."""
    asyncio.run(_truncate_all(migrated_db))

    def _make(script=(), *, tools_ok=True, json_ok=True, chat=None, **settings):
        model = ScriptedModel(script, tools_ok=tools_ok, json_ok=json_ok)
        ollama = FakeOllama(
            models=[MODEL],
            capabilities={MODEL: ["completion", "tools"]},
            chat=chat or model,
        )
        client = make_client(settings=make_settings(**settings), ollama=ollama)
        return client, model

    return _make


def send(client, message, **extra):
    return client.post(
        "/api/assistant/chat", json={"message": message, "timezone": "Europe/London", **extra}
    )


def ok(response):
    assert response.status_code == 200, response.text
    return response.json()


def make_task(client, **body):
    r = client.post("/api/tasks", json=body)
    assert r.status_code == 201, r.text
    return r.json()


# --- tools mode -------------------------------------------------------------------


def test_creates_task_through_service_layer(assistant):
    client, model = assistant(
        [
            call(
                "create_task", title="Send invoice to Acme", due="2026-12-04T17:00", priority="High"
            ),
            answer("Created 'Send invoice to Acme', due Friday 17:00."),
        ]
    )
    body = ok(send(client, "Remind me to send the Acme invoice by Friday 5pm, it's important"))
    assert body["mode"] == "tools" and body["finished"] is True
    assert body["reply"].startswith("Created")
    [action] = body["actions"]
    assert action["ok"] and action["tool"] == "create_task" and action["entity_type"] == "task"

    task = client.get(f"/api/tasks/{action['entity_id']}").json()
    assert task["origin"] == "assistant"
    assert task["priority"] == "high"
    assert task["due_at"] == "2026-12-04T17:00:00Z"  # London is UTC+0 in December

    [entry] = client.get("/api/activity", params={"entity_id": task["id"]}).json()["items"]
    assert entry["actor"] == "assistant" and entry["action"] == "created"

    # The model got the tool definitions and the tool result.
    first, second = model.agent_requests
    assert {t["function"]["name"] for t in first["tools"]} >= {"create_task", "update_task"}
    assert second["messages"][-1]["role"] == "tool"
    assert "Send invoice to Acme" in second["messages"][-1]["content"]


def test_finds_and_completes_task(assistant):
    client, model = assistant()
    task = make_task(client, title="Book dentist")
    model.script = [
        call("search_tasks", query="dentist"),
        lambda body: call("update_task", task_id=task["id"][:8], status="done"),
        answer("Marked 'Book dentist' as done."),
    ]
    body = ok(send(client, "I booked the dentist"))
    assert [a["tool"] for a in body["actions"]] == ["search_tasks", "update_task"]
    updated = client.get(f"/api/tasks/{task['id']}").json()
    assert updated["status"] == "done" and updated["completed_at"] is not None
    search_result = model.agent_requests[1]["messages"][-1]["content"]
    assert task["id"] in search_result


def test_bad_arguments_go_back_to_the_model_and_change_nothing(assistant):
    client, model = assistant(
        [
            call("update_task", task_id="12345678-0000-0000-0000-000000000000", status="done"),
            call("create_task", title="x", due="next tuesday"),
            call("delete_task", task_id="abc"),
            answer("Sorry, I could not find that task."),
        ]
    )
    body = ok(send(client, "Mark the report done"))
    assert [a["ok"] for a in body["actions"]] == [False, False, False]
    errors = [m["content"] for m in model.agent_requests[-1]["messages"] if m["role"] == "tool"]
    assert "not found" in errors[0]
    assert "not a date" in errors[1]
    assert "Unknown tool 'delete_task'" in errors[2]
    assert client.get("/api/tasks").json()["total"] == 0


def test_context_snapshot_is_in_the_system_prompt(assistant):
    client, model = assistant([answer("You have one overdue task.")])
    past = (datetime.now(UTC) - timedelta(days=2)).isoformat()
    make_task(client, title="File tax return", due_at=past)
    ok(send(client, "What's overdue?"))
    system = model.agent_requests[0]["messages"][0]
    assert system["role"] == "system"
    assert "Overdue: 1" in system["content"] and "File tax return" in system["content"]
    assert "(Europe/London)" in system["content"]


def test_writes_can_be_disabled(assistant):
    client, model = assistant([answer("Changes are turned off.")], assistant_allow_writes=False)
    status = ok(client.get("/api/assistant/status"))
    assert {t["permission"] for t in status["tools"]} == {"read"}
    ok(send(client, "Add a task"))
    names = {t["function"]["name"] for t in model.agent_requests[0]["tools"]}
    assert "create_task" not in names and "search_tasks" in names


def test_step_limit_stops_a_looping_model(assistant):
    client, _ = assistant([call("search_tasks")] * 3, assistant_max_steps=3)
    body = ok(send(client, "Loop forever"))
    assert body["finished"] is False and body["steps"] == 3
    assert "stopped after 3 steps" in body["reply"]


def test_model_failure_after_a_write_keeps_the_write(assistant):
    client, _ = assistant(
        [
            call("create_task", title="Call the bank"),
            httpx.Response(500, json={"error": "out of memory"}),
        ]
    )
    body = ok(send(client, "Remind me to call the bank"))
    assert body["finished"] is False and "out of memory" in body["error"]
    assert "Created task 'Call the bank'" in body["reply"]
    assert client.get("/api/tasks").json()["total"] == 1


# --- other modes -------------------------------------------------------------------


def test_json_mode_when_tool_calling_fails_the_test(assistant):
    client, model = assistant(
        [json_call("create_task", title="Renew passport", due="2027-01-15"), json_answer("Added.")],
        tools_ok=False,
    )
    body = ok(send(client, "I need to renew my passport by mid January"))
    assert body["mode"] == "json" and body["reply"] == "Added."
    task = client.get(f"/api/tasks/{body['actions'][0]['entity_id']}").json()
    assert task["title"] == "Renew passport" and task["origin"] == "assistant"
    first = model.agent_requests[0]
    assert "tools" not in first and first["format"]["properties"]["action"]
    assert "create_task" in first["messages"][0]["content"]  # catalog in the prompt
    assert model.agent_requests[1]["messages"][-1]["content"].startswith("Result of create_task")


def test_chat_only_mode_has_no_tools(assistant):
    client, model = assistant([answer("You have nothing due.")], tools_ok=False, json_ok=False)
    body = ok(send(client, "Add a task to buy milk"))
    assert body["mode"] == "chat_only" and body["actions"] == []
    request = model.agent_requests[0]
    assert "tools" not in request and "format" not in request
    assert "does not support actions" in request["messages"][0]["content"]


def test_forced_tools_mode_falls_back_when_model_rejects_tools(assistant):
    def chat(body):
        if body.get("tools"):
            return unsupported("tools")
        return json_answer("Hello!")

    client, _ = assistant(chat=chat, assistant_mode="tools")
    body = ok(send(client, "Hi"))
    assert body["mode"] == "json" and body["reply"] == "Hello!"


# --- conversations and status ---------------------------------------------------------


def test_conversation_is_saved_and_continued(assistant):
    client, model = assistant(
        [
            call("create_task", title="Buy milk"),
            answer("Added 'Buy milk'."),
            answer("It's due never."),
        ]
    )
    first = ok(send(client, "Add buy milk"))
    second = ok(send(client, "When is it due?", conversation_id=first["conversation_id"]))
    assert second["conversation_id"] == first["conversation_id"]

    # The second request carried the first exchange, tool traffic included.
    roles = [m["role"] for m in model.agent_requests[-1]["messages"]]
    assert roles == ["system", "user", "assistant", "tool", "assistant", "user"]

    detail = ok(client.get(f"/api/assistant/conversations/{first['conversation_id']}"))
    assert detail["title"] == "Add buy milk"
    assert [m["role"] for m in detail["messages"]] == [
        "user",
        "assistant",
        "tool",
        "assistant",
        "user",
        "assistant",
    ]
    tool_msg = detail["messages"][2]
    assert tool_msg["tool_name"] == "create_task" and tool_msg["tool_calls"][0]["ok"] is True
    assert detail["messages"][3]["model"] == MODEL and detail["messages"][3]["mode"] == "tools"

    listing = ok(client.get("/api/assistant/conversations"))
    assert listing["total"] == 1
    assert (
        client.delete(f"/api/assistant/conversations/{first['conversation_id']}").status_code == 204
    )
    assert client.get("/api/tasks").json()["total"] == 1  # deleting a chat keeps its changes


def test_unknown_conversation_is_404(assistant):
    client, _ = assistant()
    r = send(client, "hi", conversation_id="00000000-0000-0000-0000-000000000000")
    assert r.status_code == 404


def test_status_and_capability_test(assistant):
    client, _ = assistant(tools_ok=False)
    status = ok(client.get("/api/assistant/status"))
    assert status["model"] == MODEL and status["mode"] is None and status["capabilities"] is None
    tested = ok(client.post("/api/assistant/capabilities/test"))
    assert tested["mode"] == "json"
    assert tested["capabilities"]["tool_calling"]["passed"] is False
    assert tested["capabilities"]["structured_output"]["passed"] is True


def test_no_model_configured(assistant):
    client, _ = assistant(model_chat=None)
    r = send(client, "hi")
    assert r.status_code == 503 and r.json()["error"]["code"] == "model_not_configured"
    assert ok(client.get("/api/assistant/status"))["model"] is None


def test_model_not_installed(assistant):
    client, _ = assistant(model_chat="qwen3:8b")
    r = send(client, "hi")
    assert r.status_code == 503
    assert r.json()["error"]["code"] == "model_not_installed"
    assert "ollama pull qwen3:8b" in r.json()["error"]["message"]


def test_ollama_down(make_client, migrated_db):
    asyncio.run(_truncate_all(migrated_db))
    client = make_client(ollama=FakeOllama(down=True))
    r = send(client, "hi")
    assert r.status_code == 503 and r.json()["error"]["code"] == "model_unavailable"
    assert client.get("/api/assistant/conversations").json()["total"] == 0  # nothing half-saved


def test_message_validation(assistant):
    client, _ = assistant()
    assert send(client, "   ").status_code == 422
    assert send(client, "hi", timezone="Mars/Olympus").status_code == 422
