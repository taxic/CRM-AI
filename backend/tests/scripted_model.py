"""A scripted stand-in for a local model, used with FakeOllama(chat=...).

It answers the two capability probes according to `tools_ok` / `json_ok`
(simulating models with and without those abilities), and answers every
other request with the next item of `script`. Script items are either a
message dict ({"content": ...} or {"tool_calls": [...]}), an httpx.Response,
or a callable taking the request body.
"""

import json

import httpx

from app.llm.capabilities import PROBE_SCHEMA, PROBE_TOOL


def call(name: str, **arguments) -> dict:
    return {"tool_calls": [{"function": {"name": name, "arguments": arguments}}]}


def answer(text: str) -> dict:
    return {"content": text}


def json_call(name: str, **arguments) -> dict:
    return {"content": json.dumps({"action": "call_tool", "tool": name, "arguments": arguments})}


def json_answer(text: str) -> dict:
    return {"content": json.dumps({"action": "final_answer", "answer": text})}


class ScriptedModel:
    def __init__(self, script=None, *, tools_ok=True, json_ok=True):
        self.script = list(script or [])
        self.tools_ok = tools_ok
        self.json_ok = json_ok
        self.agent_requests: list[dict] = []

    def __call__(self, body: dict):
        tools = body.get("tools") or []
        if any(t["function"]["name"] == PROBE_TOOL.name for t in tools):
            if self.tools_ok:
                return call(PROBE_TOOL.name, value=42)
            return answer("I have recorded the number 42.")
        if body.get("format") == PROBE_SCHEMA:
            if self.json_ok:
                return answer('{"city": "Paris", "country": "France"}')
            return answer("Paris is in France.")
        self.agent_requests.append(body)
        if not self.script:
            raise AssertionError("Scripted model ran out of replies")
        item = self.script.pop(0)
        if callable(item):
            item = item(body)
        return item


def unsupported(feature: str = "tools") -> httpx.Response:
    return httpx.Response(
        400, json={"error": f"registry.ollama.ai/library/x does not support {feature}"}
    )
