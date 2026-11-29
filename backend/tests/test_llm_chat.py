"""Ollama chat calls, live capability tests and agent helpers (no database)."""

from zoneinfo import ZoneInfo

import httpx
import pytest

from app.agent.assistant import Turn, parse_json_action, render
from app.agent.tools import ALL_TOOLS, parse_when, simplify_schema
from app.llm.base import (
    CapabilityNotSupportedError,
    ChatMessage,
    ModelNotFoundError,
    ModelProviderError,
    ToolCall,
    ToolSpec,
)
from app.llm.capabilities import CapabilityCache, choose_mode, run_capability_tests
from app.llm.ollama import OllamaProvider
from app.models.enums import MessageRole

from .conftest import FakeOllama
from .scripted_model import ScriptedModel, answer, unsupported

MODELS = ["llama3.2:3b"]


def fake(chat, caps=("completion", "tools")):
    return FakeOllama(models=MODELS, capabilities={"llama3.2:3b": list(caps)}, chat=chat)


# --- provider.chat ------------------------------------------------------------


async def test_chat_sends_tools_format_and_options():
    ollama = fake(lambda body: answer("hi"))
    spec = ToolSpec(name="t", description="d", parameters={"type": "object", "properties": {}})
    await ollama.provider().chat(
        "llama3.2:3b",
        [
            ChatMessage(role="user", content="x"),
            ChatMessage(role="assistant", tool_calls=[ToolCall(name="t", arguments={"a": 1})]),
            ChatMessage(role="tool", content="{}", tool_name="t"),
        ],
        tools=[spec],
        response_schema={"type": "object"},
        temperature=0,
    )
    body = ollama.chat_bodies[0]
    assert body["stream"] is False
    assert body["tools"][0] == {
        "type": "function",
        "function": {"name": "t", "description": "d", "parameters": spec.parameters},
    }
    assert body["format"] == {"type": "object"}
    assert body["options"] == {"temperature": 0}
    assert body["messages"][1]["tool_calls"] == [{"function": {"name": "t", "arguments": {"a": 1}}}]
    assert body["messages"][2] == {"role": "tool", "content": "{}", "tool_name": "t"}


async def test_think_option_is_sent_only_when_configured():
    ollama = fake(lambda body: answer("hi"))
    await ollama.provider().chat("llama3.2:3b", [])
    assert "think" not in ollama.chat_bodies[-1]
    provider = OllamaProvider(
        "http://ollama.test:11434", think=False, transport=httpx.MockTransport(ollama.handler)
    )
    await provider.chat("llama3.2:3b", [])
    assert ollama.chat_bodies[-1]["think"] is False


async def test_chat_parses_tool_calls_including_string_arguments():
    ollama = fake(
        lambda body: {
            "tool_calls": [
                {"function": {"name": "a", "arguments": {"x": 1}}},
                {"function": {"name": "b", "arguments": '{"y": 2}'}},
                {"function": {"name": "c", "arguments": "not json"}},
            ]
        }
    )
    result = await ollama.provider().chat("llama3.2:3b", [ChatMessage(role="user", content="x")])
    calls = result.message.tool_calls
    assert [(c.name, c.arguments) for c in calls] == [
        ("a", {"x": 1}),
        ("b", {"y": 2}),
        ("c", {"_unparsed": "not json"}),
    ]
    assert result.duration_ms == 5.0 and result.completion_tokens == 5


async def test_chat_strips_inline_reasoning():
    ollama = fake(lambda body: answer("<think>hmm, let me see</think>\n\nThe answer."))
    result = await ollama.provider().chat("llama3.2:3b", [ChatMessage(role="user", content="x")])
    assert result.message.content == "The answer."


async def test_chat_errors_are_typed():
    missing = fake(lambda body: httpx.Response(404, json={"error": "model not found"}))
    with pytest.raises(ModelNotFoundError):
        await missing.provider().chat("llama3.2:3b", [])
    no_tools = fake(lambda body: unsupported("tools"))
    with pytest.raises(CapabilityNotSupportedError):
        await no_tools.provider().chat("llama3.2:3b", [])
    broken = fake(lambda body: httpx.Response(500, json={"error": "out of memory"}))
    with pytest.raises(ModelProviderError, match="out of memory"):
        await broken.provider().chat("llama3.2:3b", [])


# --- capability tests ------------------------------------------------------------


@pytest.mark.parametrize(
    ("tools_ok", "json_ok", "mode"),
    [
        (True, True, "tools"),
        (False, True, "json"),
        (False, False, "chat_only"),
        (True, False, "tools"),
    ],
)
async def test_capability_tests_pick_mode(tools_ok, json_ok, mode):
    ollama = fake(ScriptedModel(tools_ok=tools_ok, json_ok=json_ok))
    report = await run_capability_tests(ollama.provider(), "llama3.2:3b")
    assert report.tool_calling.passed is tools_ok
    assert report.structured_output.passed is json_ok
    assert report.recommended_mode == mode


async def test_tool_test_skipped_when_model_declares_no_tools():
    ollama = fake(ScriptedModel(), caps=("completion",))
    report = await run_capability_tests(ollama.provider(), "llama3.2:3b")
    assert not report.tool_calling.passed
    assert "not tested" in report.tool_calling.detail
    assert not any("tools" in b for b in ollama.chat_bodies)  # no tool request was sent
    assert report.recommended_mode == "json"


async def test_tool_test_fails_on_wrong_arguments_or_rejection():
    wrong = fake(
        lambda b: (
            {"tool_calls": [{"function": {"name": "record_number", "arguments": {"value": 7}}}]}
            if b.get("tools")
            else answer("{}")
        )
    )
    report = await run_capability_tests(wrong.provider(), "llama3.2:3b")
    assert not report.tool_calling.passed and "wrong arguments" in report.tool_calling.detail

    rejected = fake(lambda b: unsupported("tools") if b.get("tools") else answer("{}"))
    report = await run_capability_tests(rejected.provider(), "llama3.2:3b")
    assert not report.tool_calling.passed and "Rejected" in report.tool_calling.detail


async def test_capability_tests_raise_for_missing_model():
    with pytest.raises(ModelNotFoundError):
        await run_capability_tests(FakeOllama(models=[]).provider(), "nope:1b")


async def test_capability_cache_runs_once_until_refreshed():
    model = ScriptedModel()
    ollama = fake(model)
    cache = CapabilityCache()
    provider = ollama.provider()
    await cache.ensure(provider, "llama3.2:3b")
    await cache.ensure(provider, "llama3.2:3b")
    assert len(ollama.chat_bodies) == 2
    await cache.ensure(provider, "llama3.2:3b", refresh=True)
    assert len(ollama.chat_bodies) == 4


def test_choose_mode():
    assert choose_mode(True, False) == "tools"
    assert choose_mode(False, True) == "json"
    assert choose_mode(False, False) == "chat_only"


# --- helpers -------------------------------------------------------------------


def test_tool_schemas_are_flat_and_keep_field_names():
    for tool in ALL_TOOLS:
        text = str(tool.spec.parameters)
        assert "$ref" not in text and "anyOf" not in text, tool.name
    create = next(t for t in ALL_TOOLS if t.name == "create_task").spec.parameters
    assert "title" in create["properties"] and create["required"] == ["title"]
    assert create["properties"]["priority"]["enum"] == ["low", "normal", "high", "urgent"]


def test_simplify_schema_keeps_description_from_ref_field():
    schema = {
        "$defs": {"E": {"enum": ["a"], "type": "string", "title": "E"}},
        "properties": {
            "e": {"anyOf": [{"$ref": "#/$defs/E"}, {"type": "null"}], "description": "d"}
        },
    }
    assert simplify_schema(schema) == {
        "properties": {"e": {"enum": ["a"], "type": "string", "description": "d"}}
    }


def test_parse_when():
    tz = ZoneInfo("Europe/London")
    assert parse_when("2026-12-04", tz).isoformat() == "2026-12-04T23:59:00+00:00"
    assert parse_when("2026-07-04T17:00", tz).isoformat() == "2026-07-04T17:00:00+01:00"
    assert parse_when("2026-07-04T17:00Z", tz).isoformat() == "2026-07-04T17:00:00+00:00"
    with pytest.raises(ValueError, match="not a date"):
        parse_when("next friday", tz)


def test_parse_json_action():
    calls, text = parse_json_action('{"action": "call_tool", "tool": "x", "arguments": {"a": 1}}')
    assert calls == [ToolCall(name="x", arguments={"a": 1})] and text == ""
    assert parse_json_action('{"action": "final_answer", "answer": "hi"}') == ([], "hi")
    assert parse_json_action("plain words") == ([], "plain words")


def test_render_translates_tool_traffic_per_mode():
    turns = [
        Turn(MessageRole.user, "add a task"),
        Turn(MessageRole.assistant, calls=[{"name": "create_task", "arguments": {"title": "x"}}]),
        Turn(MessageRole.tool, '{"created": {}}', tool_name="create_task"),
        Turn(MessageRole.assistant, "Done"),
    ]
    tools = render(turns, "tools")
    assert [m.role for m in tools] == ["user", "assistant", "tool", "assistant"]
    assert tools[1].tool_calls[0].name == "create_task"
    as_json = render(turns, "json")
    assert [m.role for m in as_json] == ["user", "assistant", "user", "assistant"]
    assert '"call_tool"' in as_json[1].content and as_json[2].content.startswith("Result of")
    assert [m.role for m in render(turns, "chat_only")] == ["user", "assistant"]
