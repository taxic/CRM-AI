"""Phase 5: memories, the search index, and what the assistant remembers.

The embedding model is simulated (conftest.fake_embedding maps related words
such as "dentist" and "teeth" to the same direction); pgvector, the services
and the assistant loop are real.
"""

import asyncio

import pytest

from .conftest import FakeOllama, _truncate_all, make_settings
from .scripted_model import ScriptedModel, answer, call

pytestmark = pytest.mark.usefixtures("migrated_db")

CHAT = "llama3.2:3b"
EMBED = "nomic-embed-text"


@pytest.fixture
def setup(make_client, migrated_db):
    """Returns (client, fake ollama, scripted model) on an empty database."""
    asyncio.run(_truncate_all(migrated_db))

    def _make(script=(), *, embed_installed=True, **settings):
        model = ScriptedModel(script)
        ollama = FakeOllama(
            models=[CHAT] + ([f"{EMBED}:latest"] if embed_installed else []),
            capabilities={CHAT: ["completion", "tools"], EMBED: ["embedding"]},
            chat=model,
        )
        client = make_client(settings=make_settings(**settings), ollama=ollama)
        return client, ollama, model

    return _make


def created(response):
    assert response.status_code == 201, response.text
    return response.json()


def ok(response):
    assert response.status_code == 200, response.text
    return response.json()


def send(client, message, **extra):
    return ok(
        client.post("/api/assistant/chat", json={"message": message, "timezone": "UTC", **extra})
    )


# --- memories API -------------------------------------------------------------------


def test_memory_crud_and_audit(setup):
    client, _, _ = setup()
    person = created(client.post("/api/people", json={"name": "Ana Ruiz"}))
    memory = created(
        client.post(
            "/api/memories",
            json={
                "content": "  Ana prefers calls to emails ",
                "kind": "preference",
                "person_id": person["id"],
            },
        )
    )
    assert memory["content"] == "Ana prefers calls to emails"
    assert memory["origin"] == "user" and memory["status"] == "active"

    assert ok(client.get("/api/memories"))["total"] == 1
    assert ok(client.get("/api/memories", params={"person_id": person["id"]}))["total"] == 1

    # Archiving hides it from the default (active) list but keeps it.
    ok(client.patch(f"/api/memories/{memory['id']}", json={"status": "archived"}))
    assert ok(client.get("/api/memories"))["total"] == 0
    assert ok(client.get("/api/memories", params={"status": "archived"}))["total"] == 1

    assert client.patch(f"/api/memories/{memory['id']}", json={"content": None}).status_code == 422
    assert client.post("/api/memories", json={"content": "   "}).status_code == 422

    actions = [
        a["action"]
        for a in ok(client.get("/api/activity", params={"entity_id": memory["id"]}))["items"]
    ]
    assert actions == ["updated", "created"]

    # Memories can be linked like any other record.
    link = client.post(
        "/api/links",
        json={
            "from_type": "memory",
            "from_id": memory["id"],
            "relation": "about",
            "to_type": "person",
            "to_id": person["id"],
        },
    )
    assert link.status_code == 201, link.text

    assert client.delete(f"/api/memories/{memory['id']}").status_code == 204
    assert client.get(f"/api/memories/{memory['id']}").status_code == 404
    assert (
        ok(client.get("/api/links", params={"entity_type": "person", "entity_id": person["id"]}))[
            "total"
        ]
        == 0
    )


# --- search -------------------------------------------------------------------------


def test_keyword_search_without_embedding_model(setup):
    client, ollama, _ = setup(model_embedding=None)
    created(client.post("/api/tasks", json={"title": "Pay the Acme invoice"}))
    created(client.post("/api/memories", json={"content": "Acme pays in 60 days"}))
    created(client.post("/api/tasks", json={"title": "Water the plants"}))

    body = ok(client.get("/api/search", params={"q": "acme"}))
    assert body["mode"] == "keyword" and "MODEL_EMBEDDING" in body["notice"]
    assert {h["entity_type"] for h in body["hits"]} == {"task", "memory"}
    assert all(h["matched_by"] == ["keyword"] for h in body["hits"])
    assert ollama.embedded == []

    status = ok(client.get("/api/search/status"))
    assert status["available"] is False and status["pending"] == 0
    assert client.post("/api/search/reindex").status_code == 503


def test_semantic_search_finds_meaning_and_reindexes_changes(setup):
    client, ollama, _ = setup()
    dentist = created(client.post("/api/tasks", json={"title": "Book the dentist"}))
    created(client.post("/api/tasks", json={"title": "Renew passport"}))
    archived = created(
        client.post("/api/memories", json={"content": "Hates dental floss", "status": "archived"})
    )

    status = ok(client.get("/api/search/status"))
    assert status["available"] is True and status["pending"] == 3

    # No shared word with "dentist": found by meaning, after indexing on the way.
    body = ok(client.get("/api/search", params={"q": "teeth"}))
    assert body["mode"] == "hybrid" and body["notice"] is None
    assert body["hits"][0]["id"] == dentist["id"]
    assert body["hits"][0]["matched_by"] == ["semantic"]
    assert body["hits"][0]["similarity"] > 0.5
    assert archived["id"] not in {h["id"] for h in body["hits"]}  # archived memories never show

    status = ok(client.get("/api/search/status"))
    assert status["pending"] == 0
    tasks = next(t for t in status["types"] if t["entity_type"] == "task")
    assert tasks == {"entity_type": "task", "records": 2, "indexed": 2}

    # An edit that changes the text is re-embedded; one that doesn't is not.
    embedded_before = len(ollama.embedded)
    ok(client.patch(f"/api/tasks/{dentist['id']}", json={"priority": "high"}))
    ok(client.patch(f"/api/tasks/{dentist['id']}", json={"description": "Ask about a checkup"}))
    result = ok(client.post("/api/search/reindex"))
    assert result == {"embedding_model": EMBED, "embedded": 1, "unchanged": 0, "pending": 0}
    assert len(ollama.embedded) == embedded_before + 1

    # Deleting a record removes its vector.
    assert client.delete(f"/api/tasks/{dentist['id']}").status_code == 204
    tasks = next(
        t for t in ok(client.get("/api/search/status"))["types"] if t["entity_type"] == "task"
    )
    assert tasks["indexed"] == 1


def test_search_falls_back_when_embedding_model_is_missing(setup):
    client, _, _ = setup(embed_installed=False)
    created(client.post("/api/tasks", json={"title": "Book the dentist"}))
    body = ok(client.get("/api/search", params={"q": "dentist"}))
    assert body["mode"] == "keyword"
    assert "ollama pull nomic-embed-text" in body["notice"]
    assert [h["title"] for h in body["hits"]] == ["Book the dentist"]
    reindex = client.post("/api/search/reindex")
    assert reindex.status_code == 503 and reindex.json()["error"]["code"] == "embedding_unavailable"


# --- assistant ----------------------------------------------------------------------


def test_assistant_remembers_with_provenance_and_recalls_later(setup):
    client, _, model = setup(
        [
            call("remember", content="Matt prefers meetings before noon", kind="Preference"),
            answer("Got it, I'll remember that Matt prefers mornings."),
        ]
    )
    text = "By the way, Matt prefers meetings before noon"
    first = send(client, text)
    [action] = first["actions"]
    assert action["ok"] and action["tool"] == "remember" and action["entity_type"] == "memory"
    assert action["summary"] == "Remembered: Matt prefers meetings before noon"

    memory = ok(client.get(f"/api/memories/{action['entity_id']}"))
    assert memory["origin"] == "assistant" and memory["kind"] == "preference"
    # Provenance: the chat message it came from, word for word.
    source = ok(client.get(f"/api/sources/{memory['source_id']}"))
    assert source["kind"] == "message" and source["excerpt"] == text
    assert source["uri"] == f"/assistant?c={first['conversation_id']}"
    [entry] = ok(client.get("/api/activity", params={"entity_id": memory["id"]}))["items"]
    assert entry["actor"] == "assistant"

    # The auto-memory instructions were in the prompt.
    system = model.agent_requests[0]["messages"][0]["content"]
    assert "save it\n  with remember" in system

    # A later chat: the preference is in the context without any tool call.
    model.script = [answer("Matt prefers mornings, so 10:00 works.")]
    second = send(client, "When should I meet Matt?")
    system = model.agent_requests[-1]["messages"][0]["content"]
    assert f"[{memory['id']}] (preference) Matt prefers meetings before noon" in system
    assert {"entity_type": "memory", "id": memory["id"], "title": memory["content"]} in second[
        "recalled"
    ]
    assert ok(client.get(f"/api/memories/{memory['id']}"))["last_recalled_at"] is not None

    # Recalled items are stored with the answer, so the chat page can show them.
    stored = ok(client.get(f"/api/assistant/conversations/{second['conversation_id']}"))
    assert stored["messages"][-1]["recalled"] == second["recalled"]


def test_relevant_records_are_recalled_by_meaning(setup):
    client, _, model = setup([answer("You have a dentist task.")])
    task = created(client.post("/api/tasks", json={"title": "Book the dentist"}))
    fact = created(client.post("/api/memories", json={"content": "Dr Lee is my dentist"}))
    created(client.post("/api/tasks", json={"title": "Renew passport"}))

    reply = send(client, "anything about my teeth?")
    recalled = {i["id"] for i in reply["recalled"]}
    assert {task["id"], fact["id"]} <= recalled
    system = model.agent_requests[0]["messages"][0]["content"]
    assert f"[{fact['id']}]" in system and f"task [{task['id']}]" in system


def test_remember_deduplicates_and_update_memory_forgets_by_prefix(setup):
    client, _, model = setup()
    memory = created(
        client.post("/api/memories", json={"content": "Always write emails in Spanish"})
    )
    model.script = [
        call("remember", content="always write emails in  spanish"),
        call("update_memory", memory_id=memory["id"][:8], status="archived"),
        answer("Done."),
    ]
    reply = send(client, "Forget the Spanish emails rule")
    first, second = reply["actions"]
    assert first["ok"] and first["summary"].startswith("Already remembered")
    assert second["ok"] and second["summary"] == "Forgot: Always write emails in Spanish"
    assert ok(client.get("/api/memories"))["total"] == 0
    assert ok(client.get(f"/api/memories/{memory['id']}"))["status"] == "archived"


def test_ask_only_memory_and_read_only_mode(setup):
    client, _, model = setup([answer("ok")], assistant_auto_memory=False)
    send(client, "hello")
    system = model.agent_requests[0]["messages"][0]["content"]
    assert "only when the user explicitly asks" in system
    assert ok(client.get("/api/assistant/status"))["auto_memory"] is False

    client, _, model = setup([answer("ok")], assistant_allow_writes=False)
    send(client, "hello")
    tools = {t["function"]["name"] for t in model.agent_requests[0]["tools"]}
    assert "search_memory" in tools and "remember" not in tools


def test_search_memory_tool(setup):
    client, _, model = setup()
    created(client.post("/api/memories", json={"content": "Office coffee machine is on floor 3"}))
    model.script = [call("search_memory", query="where can I get an espresso"), answer("Floor 3.")]
    reply = send(client, "quick question")
    [action] = reply["actions"]
    assert action["ok"] and action["tool"] == "search_memory"
    tool_result = model.agent_requests[-1]["messages"][-1]["content"]
    assert "floor 3" in tool_result
