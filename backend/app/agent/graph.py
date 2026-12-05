"""The assistant's agent loop as a LangGraph graph (Phase 8).

    START ─► agent ──(tool calls)──► tools ─► agent ...
               │
               └─(answer)─► END, or ─► wait ─(interrupt)─ ... resumed ─► agent

* `agent` asks the model for the next step (tool calls or the answer), and
  falls back from tools to JSON to chat-only mode if the model rejects one.
* `tools` runs the requested tools through the validated registry. Writes that
  need approval are checked and held (see app/agent/tools.py) and their
  approval ids are remembered in the state.
* `wait` is reached when the model has answered but some of its changes are
  still waiting for approval. It interrupts the graph; the state is saved in
  the database (app/agent/checkpoint.py) and the run is marked `waiting`.
  When every approval is decided, the worker resumes the run with the
  outcomes: they reach the model as an "Approval update" and it carries on,
  for example with a step that needed the id of the task just approved.

The state holds only plain data (turns as dicts), so it can be checkpointed.
Everything live (database session, provider, tool registry, the context
snapshot) is passed per run as the graph's runtime context.
"""

import logging
import operator
from dataclasses import dataclass
from typing import TYPE_CHECKING, Annotated, Any, TypedDict

from langgraph.graph import END, START, StateGraph
from langgraph.runtime import Runtime
from langgraph.types import interrupt

from app.agent import prompts
from app.agent.tools import ToolContext, to_text
from app.llm.base import CapabilityNotSupportedError, ChatMessage, ModelProviderError, ToolCall
from app.models.enums import MessageRole

if TYPE_CHECKING:
    from app.agent.assistant import Assistant, Turn

logger = logging.getLogger(__name__)

FALLBACK = {"tools": "json", "json": "chat_only"}
APPROVAL_UPDATE = "approval_update"


class AgentState(TypedDict, total=False):
    text: str  # the user's message that started the run
    mode: str
    turns: Annotated[list[dict[str, Any]], operator.add]  # this run's exchange
    actions: Annotated[list[dict[str, Any]], operator.add]
    steps: int  # model calls since the run started or was resumed
    final: str | None
    finished: bool
    error: str | None
    pending: list[str]  # approval ids proposed and not yet reported back
    resumed: int


@dataclass
class RunContext:
    """Live objects for one invocation of the graph (not checkpointed)."""

    assistant: "Assistant"
    tool_ctx: ToolContext
    model: str
    history: list["Turn"]
    snapshot: str
    memory: str
    hold_writes: bool
    unattended: bool


def turn_to_dict(t: "Turn") -> dict[str, Any]:
    return {
        "role": t.role.value,
        "content": t.content,
        "calls": t.calls,
        "tool_name": t.tool_name,
        "id": str(t.id) if t.id else None,
    }


def turn_from_dict(d: dict[str, Any]) -> "Turn":
    import uuid

    from app.agent.assistant import Turn

    return Turn(
        MessageRole(d["role"]),
        d.get("content") or "",
        list(d.get("calls") or []),
        d.get("tool_name"),
        uuid.UUID(d["id"]) if d.get("id") else None,
    )


async def agent_node(state: AgentState, runtime: Runtime[RunContext]) -> dict[str, Any]:
    from app.agent.assistant import model_error, render

    rc = runtime.context
    a = rc.assistant
    mode = state["mode"]
    steps = state.get("steps", 0)
    if steps >= a.settings.assistant_max_steps:
        return {"final": None, "finished": False}
    turns = [turn_from_dict(t) for t in state.get("turns", [])]
    while True:
        specs = [] if mode == "chat_only" else a.registry.specs
        system = prompts.system_prompt(
            mode,
            rc.snapshot,
            specs,
            writes=a.settings.assistant_allow_writes,
            auto_memory=a.settings.assistant_auto_memory,
            memory=rc.memory,
            approval=rc.hold_writes,
            unattended=rc.unattended,
        )
        messages = [ChatMessage(role="system", content=system)] + render(rc.history + turns, mode)
        try:
            calls, answer = await a._step(mode, rc.model, messages)
            break
        except CapabilityNotSupportedError as exc:
            if mode not in FALLBACK:
                raise model_error(exc, rc.model) from exc
            logger.warning("Model %s rejected %s mode (%s); falling back", rc.model, mode, exc)
            mode = FALLBACK[mode]
        except ModelProviderError as exc:
            if not state.get("actions") and not state.get("resumed"):
                raise model_error(exc, rc.model) from exc
            # Keep what was already done; tell the user the run was cut short.
            return {
                "mode": mode,
                "steps": steps + 1,
                "error": model_error(exc, rc.model).message,
                "final": None,
                "finished": False,
            }

    if calls:
        call_turn = {
            "role": MessageRole.assistant.value,
            "content": "",
            "calls": [{"name": c.name, "arguments": c.arguments} for c in calls],
            "tool_name": None,
            "id": None,
        }
        return {"mode": mode, "steps": steps + 1, "turns": [call_turn], "final": None}

    if not answer.strip():
        done = any(x["ok"] for x in state.get("actions", []))
        answer = "Done." if done else "(The model returned an empty reply.)"
    final_turn = {
        "role": MessageRole.assistant.value,
        "content": answer,
        "calls": [],
        "tool_name": None,
        "id": None,
    }
    return {
        "mode": mode,
        "steps": steps + 1,
        "turns": [final_turn],
        "final": answer,
        "finished": True,
    }


async def tools_node(state: AgentState, runtime: Runtime[RunContext]) -> dict[str, Any]:
    from app.agent.assistant import _action

    rc = runtime.context
    last = state["turns"][-1]
    new_turns: list[dict[str, Any]] = []
    actions: list[dict[str, Any]] = []
    pending = list(state.get("pending") or [])
    for c in last["calls"]:
        call = ToolCall(name=c["name"], arguments=c["arguments"])
        ok, outcome = await rc.assistant.registry.execute(rc.tool_ctx, call.name, call.arguments)
        action = _action(call, ok, outcome).model_dump(mode="json")
        actions.append(action)
        if outcome.approval_id:
            pending.append(str(outcome.approval_id))
        new_turns.append(
            {
                "role": MessageRole.tool.value,
                "content": to_text(outcome.data),
                "calls": [action],
                "tool_name": call.name,
                "id": None,
            }
        )
    return {"turns": new_turns, "actions": actions, "pending": pending}


def wait_node(state: AgentState) -> dict[str, Any]:
    """Pause until the approvals are decided. Resumed with their outcomes:
    [{"approval_id", "summary", "status", "result", "error"}...]."""
    outcomes: list[dict[str, Any]] = interrupt({"approvals": state.get("pending") or []})
    lines = []
    for o in outcomes:
        if o["status"] == "approved":
            result = f" Result: {o['result']}" if o.get("result") else ""
            lines.append(f"- Approved and done: {o['summary']}.{result}")
        elif o["status"] == "rejected":
            lines.append(f"- Rejected by the user, not done: {o['summary']}")
        else:
            lines.append(f"- Approved, but it failed: {o['summary']} ({o.get('error') or ''})")
    content = (
        "Approval update. The user decided on the changes you proposed:\n"
        + "\n".join(lines)
        + "\nContinue with the original request if anything is left to do (do not redo "
        "these). Otherwise confirm briefly."
    )
    action = {
        "tool": APPROVAL_UPDATE,
        "arguments": {},
        "ok": True,
        "summary": "; ".join(
            f"{'Approved' if o['status'] == 'approved' else o['status'].capitalize()}: "
            f"{o['summary']}"
            for o in outcomes
        ),
        "entity_type": None,
        "entity_id": None,
        "approval_id": None,
    }
    return {
        "turns": [
            {
                "role": MessageRole.tool.value,
                "content": content,
                "calls": [action],
                "tool_name": APPROVAL_UPDATE,
                "id": None,
            }
        ],
        "pending": [],
        "steps": 0,
        "final": None,
        "finished": False,
        "error": None,
        "resumed": state.get("resumed", 0) + 1,
    }


def after_agent(state: AgentState) -> str:
    if state.get("final") is None:
        last = (state.get("turns") or [{}])[-1]
        if last.get("calls") and last.get("role") == MessageRole.assistant.value:
            return "tools"
        return END  # out of steps or cut short
    return "wait" if state.get("pending") else END


def build_graph(checkpointer):
    g = StateGraph(AgentState, context_schema=RunContext)
    g.add_node("agent", agent_node)
    g.add_node("tools", tools_node)
    g.add_node("wait", wait_node)
    g.add_edge(START, "agent")
    g.add_conditional_edges("agent", after_agent, ["tools", "wait", END])
    g.add_edge("tools", "agent")
    g.add_edge("wait", "agent")
    return g.compile(checkpointer=checkpointer)
