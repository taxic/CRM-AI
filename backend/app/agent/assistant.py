"""The Phase 4 assistant: one agent that answers questions and manages tasks.

Flow for one user message:

1. Pick the agent mode for the configured chat model (from live capability
   tests, see app/llm/capabilities.py, unless ASSISTANT_MODE forces one).
2. Build a context snapshot (overdue/upcoming tasks, the week's events, open
   commitments), recall what is remembered (standing preferences and the
   memories/records matching the message), and the system prompt for that mode.
3. Loop, at most ASSISTANT_MAX_STEPS model calls: the model either asks for
   tools, which run through the validated tool registry, or gives its answer.
4. Save the whole exchange (user message, tool calls, tool results, answer) to
   the conversation, in the caller's transaction.

Since Phase 8 the loop is a LangGraph graph (app/agent/graph.py). A held
write is checked and saved as an Approval, carried out by
app/agent/approvals.py when the user approves it; the run itself is paused at
a graph interrupt and resumed by the worker once every approval it proposed
is decided, so the assistant can continue a multi-step request.
"""

import json
import logging
import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from langgraph.types import Command
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agent import prompts
from app.agent.checkpoint import SessionCheckpointSaver
from app.agent.context import build_snapshot, recall
from app.agent.graph import APPROVAL_UPDATE, RunContext, build_graph, turn_from_dict, turn_to_dict
from app.agent.tools import ToolContext, ToolOutcome, ToolRegistry
from app.core.config import Settings
from app.core.errors import NotFoundError, ServiceUnavailableError
from app.llm.base import (
    ChatMessage,
    ModelNotFoundError,
    ModelProvider,
    ModelProviderError,
    ProviderTimeoutError,
    ProviderUnavailableError,
    ToolCall,
)
from app.llm.capabilities import AgentMode, CapabilityCache, CapabilityReport
from app.models import AgentRun, Approval, Conversation, ConversationMessage
from app.models.enums import AgentRunStatus, ApprovalStatus, EntityType, MessageRole
from app.services.recurrence import get_zone
from app.services.search import SearchEngine

logger = logging.getLogger(__name__)


class AgentAction(BaseModel):
    tool: str
    arguments: dict[str, Any]
    ok: bool
    summary: str
    entity_type: EntityType | None = None
    entity_id: uuid.UUID | None = None
    # Held for the user's approval instead of being carried out.
    approval_id: uuid.UUID | None = None


class RecalledItem(BaseModel):
    entity_type: EntityType
    id: uuid.UUID
    title: str


class AgentReply(BaseModel):
    conversation_id: uuid.UUID
    # The LangGraph thread of this run (see app/agent/graph.py).
    run_id: uuid.UUID | None = None
    reply: str
    mode: AgentMode
    model: str
    actions: list[AgentAction]
    recalled: list[RecalledItem] = []
    steps: int
    finished: bool
    # Paused until the proposed changes are approved or rejected; then it continues.
    waiting_for_approval: bool = False
    error: str | None = None


@dataclass
class Turn:
    """One message of the exchange, provider-neutral (what gets stored)."""

    role: MessageRole
    content: str = ""
    calls: list[dict[str, Any]] = field(default_factory=list)
    tool_name: str | None = None
    id: uuid.UUID | None = None
    recalled: list[dict[str, Any]] = field(default_factory=list)


def model_error(exc: ModelProviderError, model: str) -> ServiceUnavailableError:
    if isinstance(exc, ModelNotFoundError):
        return ServiceUnavailableError(
            f"The chat model '{model}' is not installed. Run: ollama pull {model}",
            code="model_not_installed",
        )
    if isinstance(exc, ProviderTimeoutError):
        return ServiceUnavailableError(
            "The model took too long to answer. Try again, use a smaller model, "
            "or raise OLLAMA_TIMEOUT_SECONDS.",
            code="model_timeout",
        )
    if isinstance(exc, ProviderUnavailableError):
        return ServiceUnavailableError(
            "Cannot reach Ollama. Check that it is running and OLLAMA_BASE_URL is right.",
            code="model_unavailable",
        )
    return ServiceUnavailableError(f"The model request failed: {exc}", code="model_error")


class Assistant:
    def __init__(
        self,
        provider: ModelProvider,
        settings: Settings,
        capabilities: CapabilityCache,
        *,
        clock=lambda: datetime.now(UTC),
    ):
        self.provider = provider
        self.settings = settings
        self.capabilities = capabilities
        self.clock = clock
        self.registry = ToolRegistry.default(allow_writes=settings.assistant_allow_writes)
        self.search = SearchEngine(provider, settings)

    async def load_tools(self, session: AsyncSession) -> ToolRegistry:
        """Built-in tools plus those of connected integrations, as of now."""
        self.registry = await ToolRegistry.load(
            session, self.settings, allow_writes=self.settings.assistant_allow_writes
        )
        return self.registry

    @property
    def model(self) -> str:
        model = self.settings.model_chat
        if not model:
            raise ServiceUnavailableError(
                "No chat model is configured. Install one (e.g. `ollama pull qwen3:8b`) "
                "and set MODEL_CHAT.",
                code="model_not_configured",
            )
        return model

    async def resolve_mode(
        self, *, refresh: bool = False
    ) -> tuple[AgentMode, CapabilityReport | None]:
        model = self.model
        if self.settings.assistant_mode != "auto":
            return self.settings.assistant_mode, self.capabilities.get(model)
        try:
            report = await self.capabilities.ensure(self.provider, model, refresh=refresh)
        except ModelProviderError as exc:
            raise model_error(exc, model) from exc
        return report.recommended_mode, report

    async def test_capabilities(self) -> CapabilityReport:
        """Re-run the live tests, even when a mode is forced (to show results)."""
        model = self.model
        try:
            return await self.capabilities.ensure(self.provider, model, refresh=True)
        except ModelProviderError as exc:
            raise model_error(exc, model) from exc

    # --- public entry point ---------------------------------------------------

    async def chat(
        self,
        session: AsyncSession,
        text: str,
        *,
        conversation_id: uuid.UUID | None = None,
        timezone: str | None = None,
        unattended: bool = False,
        automation_id: uuid.UUID | None = None,
        title: str | None = None,
    ) -> AgentReply:
        """Answer one message.

        `unattended` marks runs nobody is watching (scheduled automations):
        with ASSISTANT_APPROVAL=unattended (the default) their writes are held
        for approval. With `always` every write is held, with `never` none.
        A run whose changes wait for approval is paused, and resumed by the
        worker (see `resume`) once they are decided.
        """
        model = self.model
        tz_name = get_zone(timezone or self.settings.default_timezone).key
        mode, _ = await self.resolve_mode()  # fails fast if the model is unusable
        await self.load_tools(session)
        conversation = await self._conversation(session, conversation_id, title or text)
        approval = self.settings.assistant_approval
        hold_writes = approval == "always" or (approval == "unattended" and unattended)
        run = AgentRun(
            conversation_id=conversation.id,
            automation_id=automation_id,
            timezone=tz_name,
            unattended=unattended,
            start_seq=await self._next_seq(session, conversation.id),
        )
        session.add(run)
        await session.flush()
        user_turn = Turn(MessageRole.user, text, id=uuid.uuid4())
        state: dict[str, Any] = {
            "text": text,
            "mode": mode,
            "turns": [turn_to_dict(user_turn)],
            "actions": [],
            "steps": 0,
            "final": None,
            "finished": False,
            "error": None,
            "pending": [],
            "resumed": 0,
        }
        return await self._run(
            session, run, conversation, state, model=model, hold_writes=hold_writes
        )

    async def resume(self, session: AsyncSession, run_id: uuid.UUID) -> AgentReply | None:
        """Continue a paused run once all its approvals are decided.

        Returns None when the run is not waiting or some approval is still
        pending. The continuation is added to the run's conversation.
        """
        run = await session.scalar(
            select(AgentRun).where(AgentRun.id == run_id).with_for_update(skip_locked=True)
        )
        if run is None or run.status != AgentRunStatus.waiting:
            return None
        graph = build_graph(SessionCheckpointSaver(session))
        config = {"configurable": {"thread_id": str(run.id)}}
        snapshot = await graph.aget_state(config)
        values = dict(snapshot.values or {})
        ids = [uuid.UUID(i) for i in values.get("pending") or []]
        approvals = {
            a.id: a for a in await session.scalars(select(Approval).where(Approval.id.in_(ids)))
        }
        if any(a.status == ApprovalStatus.pending for a in approvals.values()):
            return None
        if not snapshot.next:  # nothing to resume (checkpoint lost)
            run.status = AgentRunStatus.done
            return None
        outcomes = [
            {
                "approval_id": str(i),
                "summary": approvals[i].summary if i in approvals else "a proposed change",
                "status": approvals[i].status.value if i in approvals else "failed",
                "result": _result_text(approvals[i]) if i in approvals else None,
                "error": approvals[i].error if i in approvals else "it no longer exists",
            }
            for i in ids
        ]
        conversation = await session.get(Conversation, run.conversation_id)
        if conversation is None:
            run.status = AgentRunStatus.failed
            run.error = "The conversation was deleted"
            await SessionCheckpointSaver(session).adelete_thread(str(run.id))
            return None
        model = self.model
        await self.load_tools(session)
        approval = self.settings.assistant_approval
        hold_writes = approval == "always" or (approval == "unattended" and run.unattended)
        run.resumes += 1
        return await self._run(
            session,
            run,
            conversation,
            Command(resume=outcomes),
            model=model,
            hold_writes=hold_writes,
            text=values.get("text") or "",
            graph=graph,
        )

    async def _run(
        self,
        session: AsyncSession,
        run: AgentRun,
        conversation: Conversation,
        graph_input: Any,
        *,
        model: str,
        hold_writes: bool,
        text: str | None = None,
        graph=None,
    ) -> AgentReply:
        text = text if text is not None else graph_input["text"]
        tz = get_zone(run.timezone)
        now = self.clock()
        history = await self._history(session, conversation.id, before_seq=run.start_seq)
        snapshot = await build_snapshot(session, now, tz)
        memory = await recall(
            session,
            self.search,
            text,
            standing_limit=self.settings.assistant_context_memories,
            hit_limit=self.settings.assistant_context_hits,
            now=now,
        )
        message_id = None
        if isinstance(graph_input, dict):
            message_id = uuid.UUID(graph_input["turns"][0]["id"])
        ctx = ToolContext(
            session=session,
            tz=tz,
            now=now,
            search=self.search,
            conversation_id=conversation.id,
            conversation_title=conversation.title,
            message_id=message_id,
            message_text=text,
            hold_writes=hold_writes,
            automation_id=run.automation_id,
            run_id=run.id,
        )
        rc = RunContext(
            assistant=self,
            tool_ctx=ctx,
            model=model,
            history=history,
            snapshot=snapshot.text,
            memory=memory.text,
            hold_writes=hold_writes,
            unattended=run.unattended,
        )
        saver = SessionCheckpointSaver(session)
        graph = graph or build_graph(saver)
        config = {
            "configurable": {"thread_id": str(run.id)},
            "recursion_limit": self.settings.assistant_max_steps * 2 + 10,
        }
        result = await graph.ainvoke(graph_input, config, context=rc, durability="exit")
        waiting = bool(result.get("__interrupt__"))

        turns = [turn_from_dict(t) for t in result.get("turns", [])]
        actions = [AgentAction.model_validate(x) for x in result.get("actions", [])]
        final = result.get("final")
        finished = bool(result.get("finished")) and final is not None
        error = result.get("error")
        new_turns = turns[run.saved_turns :]
        if final is None:
            final = _unfinished_reply(actions, error, self.settings.assistant_max_steps)
            new_turns.append(Turn(MessageRole.assistant, final))
        if new_turns and new_turns[-1].role == MessageRole.assistant:
            new_turns[-1].recalled = memory.items
        await self._save(session, conversation, new_turns, model=model, mode=result["mode"])
        run.saved_turns = len(turns) + (0 if result.get("final") is not None else 1)
        if waiting:
            run.status = AgentRunStatus.waiting
        else:
            run.status = AgentRunStatus.done
            await saver.adelete_thread(str(run.id))
        run.error = error
        return AgentReply(
            conversation_id=conversation.id,
            run_id=run.id,
            reply=final,
            mode=result["mode"],
            model=model,
            actions=actions,
            recalled=[RecalledItem.model_validate(i) for i in memory.items],
            steps=result.get("steps", 0),
            finished=finished,
            waiting_for_approval=waiting,
            error=error,
        )

    # --- model step -------------------------------------------------------------

    async def _step(
        self, mode: AgentMode, model: str, messages: list[ChatMessage]
    ) -> tuple[list[ToolCall], str]:
        temperature = self.settings.assistant_temperature
        if mode == "tools":
            result = await self.provider.chat(
                model, messages, tools=self.registry.specs, temperature=temperature
            )
            return result.message.tool_calls, result.message.content
        if mode == "json":
            schema = prompts.json_action_schema(list(self.registry.tools))
            result = await self.provider.chat(
                model, messages, response_schema=schema, temperature=temperature
            )
            return parse_json_action(result.message.content)
        result = await self.provider.chat(model, messages, temperature=temperature)
        return [], result.message.content

    # --- persistence ------------------------------------------------------------

    async def _conversation(
        self, session: AsyncSession, conversation_id: uuid.UUID | None, text: str
    ) -> Conversation:
        if conversation_id is not None:
            conversation = await session.get(Conversation, conversation_id)
            if conversation is None:
                raise NotFoundError(f"conversation {conversation_id} not found")
            return conversation
        title = " ".join(text.split())
        conversation = Conversation(title=title[:77] + "..." if len(title) > 80 else title)
        session.add(conversation)
        await session.flush()
        return conversation

    async def _next_seq(self, session: AsyncSession, conversation_id: uuid.UUID) -> int:
        last = (
            await session.execute(
                select(func.max(ConversationMessage.seq)).where(
                    ConversationMessage.conversation_id == conversation_id
                )
            )
        ).scalar_one()
        return 0 if last is None else last + 1

    async def _history(
        self, session: AsyncSession, conversation_id: uuid.UUID, *, before_seq: int
    ) -> list[Turn]:
        limit = self.settings.assistant_history_messages
        if limit == 0:
            return []
        rows = list(
            await session.scalars(
                select(ConversationMessage)
                .where(
                    ConversationMessage.conversation_id == conversation_id,
                    ConversationMessage.seq < before_seq,
                )
                .order_by(ConversationMessage.seq.desc())
                .limit(limit)
            )
        )[::-1]
        # Never start mid-exchange (with a dangling tool call or result).
        while rows and rows[0].role != MessageRole.user:
            rows.pop(0)
        return [Turn(r.role, r.content, list(r.tool_calls or []), r.tool_name) for r in rows]

    async def _save(
        self,
        session: AsyncSession,
        conversation: Conversation,
        turns: list[Turn],
        *,
        model: str,
        mode: str,
    ) -> None:
        last = (
            await session.execute(
                select(func.max(ConversationMessage.seq)).where(
                    ConversationMessage.conversation_id == conversation.id
                )
            )
        ).scalar_one()
        seq = -1 if last is None else last
        for turn in turns:
            seq += 1
            is_assistant = turn.role == MessageRole.assistant
            session.add(
                ConversationMessage(
                    **({"id": turn.id} if turn.id else {}),
                    conversation_id=conversation.id,
                    seq=seq,
                    role=turn.role,
                    content=turn.content,
                    tool_calls=turn.calls,
                    tool_name=turn.tool_name,
                    model=model if is_assistant else None,
                    mode=mode if is_assistant else None,
                    recalled=turn.recalled,
                )
            )
        conversation.updated_at = self.clock()
        await session.flush()


# --- helpers -------------------------------------------------------------------


def render(turns: list[Turn], mode: AgentMode) -> list[ChatMessage]:
    """Turn stored, provider-neutral turns into chat messages for a mode."""
    out: list[ChatMessage] = []
    for t in turns:
        if t.role == MessageRole.user:
            out.append(ChatMessage(role="user", content=t.content))
        elif t.role == MessageRole.assistant and not t.calls:
            out.append(ChatMessage(role="assistant", content=t.content))
        elif t.role == MessageRole.assistant:  # asked for tools
            if mode == "tools":
                out.append(
                    ChatMessage(
                        role="assistant",
                        content=t.content,
                        tool_calls=[
                            ToolCall(name=c["name"], arguments=c["arguments"]) for c in t.calls
                        ],
                    )
                )
            elif mode == "json":
                for c in t.calls:
                    out.append(
                        ChatMessage(
                            role="assistant",
                            content=json.dumps(
                                {
                                    "action": "call_tool",
                                    "tool": c["name"],
                                    "arguments": c["arguments"],
                                }
                            ),
                        )
                    )
        elif t.role == MessageRole.tool and t.tool_name == APPROVAL_UPDATE:
            out.append(ChatMessage(role="user", content=t.content))
        elif t.role == MessageRole.tool:
            if mode == "tools":
                out.append(ChatMessage(role="tool", content=t.content, tool_name=t.tool_name))
            elif mode == "json":
                out.append(
                    ChatMessage(role="user", content=f"Result of {t.tool_name}: {t.content}")
                )
            # chat_only: earlier tool traffic is dropped; the answers remain.
    return out


def parse_json_action(content: str) -> tuple[list[ToolCall], str]:
    """Read a JSON-mode reply. Anything unreadable is treated as the answer."""
    try:
        data = json.loads(content)
    except ValueError:
        return [], content
    if not isinstance(data, dict):
        return [], content
    if data.get("action") == "call_tool" and isinstance(data.get("tool"), str):
        args = data.get("arguments")
        return [ToolCall(name=data["tool"], arguments=args if isinstance(args, dict) else {})], ""
    answer = data.get("answer")
    return [], answer if isinstance(answer, str) else content


def _action(call: ToolCall, ok: bool, outcome: ToolOutcome) -> AgentAction:
    return AgentAction(
        tool=call.name,
        arguments=call.arguments,
        ok=ok,
        summary=outcome.summary,
        entity_type=outcome.entity_type,
        entity_id=outcome.entity_id,
        approval_id=outcome.approval_id,
    )


def _result_text(approval: Approval) -> str | None:
    if approval.status != ApprovalStatus.approved:
        return None
    text = approval.result_summary or ""
    if approval.entity_type and approval.entity_id:
        text += f" ({approval.entity_type.value} id {approval.entity_id})"
    return text.strip() or None


def _unfinished_reply(actions: list[AgentAction], error: str | None, max_steps: int) -> str:
    done = [a.summary for a in actions if a.ok and a.entity_id]
    head = error or f"I stopped after {max_steps} steps without finishing."
    if done:
        return head + " What I did: " + "; ".join(done) + "."
    return head
