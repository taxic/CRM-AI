"""Live capability tests.

What a model *reports* (`/api/show`) and what it *does* are different
things: some models advertise tool support and then answer in prose, others
emit malformed arguments. Before the agent relies on tool calling or
structured output, it runs two tiny, deterministic tests against the actual
model and picks a mode from the results:

    tools      native tool calling works
    json       tool calling does not, but schema-constrained JSON does
    chat_only  neither works: the agent can answer but cannot take actions

Results are cached in memory per model (they cost two short model calls) and
can be re-run on demand from the API.
"""

import json
import logging
import time
from datetime import UTC, datetime
from typing import Literal

from pydantic import BaseModel

from app.llm.base import (
    CapabilityNotSupportedError,
    ChatMessage,
    ModelCapabilities,
    ModelNotFoundError,
    ModelProvider,
    ModelProviderError,
    ToolSpec,
)

logger = logging.getLogger(__name__)

AgentMode = Literal["tools", "json", "chat_only"]

PROBE_TOOL = ToolSpec(
    name="record_number",
    description="Record a number for later.",
    parameters={
        "type": "object",
        "properties": {"value": {"type": "integer", "description": "The number to record"}},
        "required": ["value"],
    },
)

PROBE_SCHEMA = {
    "type": "object",
    "properties": {
        "city": {"type": "string"},
        "country": {"type": "string"},
    },
    "required": ["city", "country"],
}


class ProbeResult(BaseModel):
    passed: bool
    detail: str
    latency_ms: float | None = None


class CapabilityReport(BaseModel):
    model: str
    declared: ModelCapabilities | None
    tool_calling: ProbeResult
    structured_output: ProbeResult
    recommended_mode: AgentMode
    tested_at: datetime


def choose_mode(tool_calling: bool, structured_output: bool) -> AgentMode:
    if tool_calling:
        return "tools"
    if structured_output:
        return "json"
    return "chat_only"


async def probe_tool_calling(
    provider: ModelProvider, model: str, declared: ModelCapabilities | None
) -> ProbeResult:
    if declared is not None and declared.tools is False:
        return ProbeResult(passed=False, detail="Model does not declare tool support; not tested")
    started = time.perf_counter()
    try:
        result = await provider.chat(
            model,
            [
                ChatMessage(role="system", content="You can call tools. Use them when asked."),
                ChatMessage(role="user", content="Use the record_number tool to record 42."),
            ],
            tools=[PROBE_TOOL],
            temperature=0,
        )
    except CapabilityNotSupportedError as exc:
        return ProbeResult(passed=False, detail=f"Rejected by the model: {exc}")
    elapsed = round((time.perf_counter() - started) * 1000, 1)
    calls = [c for c in result.message.tool_calls if c.name == PROBE_TOOL.name]
    if not calls:
        return ProbeResult(
            passed=False,
            detail="Model answered in text instead of calling the tool",
            latency_ms=elapsed,
        )
    value = calls[0].arguments.get("value")
    if str(value).strip() != "42":
        return ProbeResult(
            passed=False,
            detail=f"Tool called with wrong arguments: {calls[0].arguments}",
            latency_ms=elapsed,
        )
    return ProbeResult(
        passed=True, detail="Called the tool with correct arguments", latency_ms=elapsed
    )


async def probe_structured_output(provider: ModelProvider, model: str) -> ProbeResult:
    started = time.perf_counter()
    try:
        result = await provider.chat(
            model,
            [
                ChatMessage(
                    role="user",
                    content="Return JSON with the city 'Paris' and the country it is in.",
                )
            ],
            response_schema=PROBE_SCHEMA,
            temperature=0,
        )
    except CapabilityNotSupportedError as exc:
        return ProbeResult(passed=False, detail=f"Rejected by the model: {exc}")
    elapsed = round((time.perf_counter() - started) * 1000, 1)
    try:
        data = json.loads(result.message.content)
    except ValueError:
        return ProbeResult(passed=False, detail="Output was not valid JSON", latency_ms=elapsed)
    if not isinstance(data, dict) or not all(
        isinstance(data.get(k), str) for k in ("city", "country")
    ):
        return ProbeResult(
            passed=False, detail="JSON did not match the requested schema", latency_ms=elapsed
        )
    if "paris" not in data["city"].lower() or "france" not in data["country"].lower():
        return ProbeResult(
            passed=False,
            detail=f"JSON had the right shape but wrong content: {data}",
            latency_ms=elapsed,
        )
    return ProbeResult(
        passed=True, detail="Returned valid JSON matching the schema", latency_ms=elapsed
    )


async def run_capability_tests(provider: ModelProvider, model: str) -> CapabilityReport:
    """Run both probes. Raises ModelNotFoundError / availability errors so the
    caller can tell the user to install the model or start Ollama."""
    declared: ModelCapabilities | None = None
    try:
        declared = await provider.get_capabilities(model)
    except ModelNotFoundError:
        raise
    except ModelProviderError as exc:
        logger.info("Could not read declared capabilities for %s: %s", model, exc)
    tools = await probe_tool_calling(provider, model, declared)
    structured = await probe_structured_output(provider, model)
    report = CapabilityReport(
        model=model,
        declared=declared,
        tool_calling=tools,
        structured_output=structured,
        recommended_mode=choose_mode(tools.passed, structured.passed),
        tested_at=datetime.now(UTC),
    )
    logger.info(
        "Capability tests for %s: tools=%s structured=%s -> %s",
        model,
        tools.passed,
        structured.passed,
        report.recommended_mode,
    )
    return report


class CapabilityCache:
    """In-memory cache of capability reports, one per model name."""

    def __init__(self) -> None:
        self._reports: dict[str, CapabilityReport] = {}

    def get(self, model: str) -> CapabilityReport | None:
        return self._reports.get(model)

    async def ensure(
        self, provider: ModelProvider, model: str, *, refresh: bool = False
    ) -> CapabilityReport:
        if refresh or model not in self._reports:
            self._reports[model] = await run_capability_tests(provider, model)
        return self._reports[model]
