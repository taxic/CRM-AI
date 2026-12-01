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

The loop is deliberately plain Python. Approvals (Phase 6) are stored as
pending actions rather than graph interrupts: a held write is checked, saved
as an Approval, and carried out later by app/agent/approvals.py when the user
approves it. A graph runtime (LangGraph) is left for multi-step workflows.
"""

import json
import logging
import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agent import prompts
from app.agent.context import build_snapshot, recall
from app.agent.tools import ToolContext, ToolOutcome, ToolRegistry, to_text
from app.core.config import Settings
from app.core.errors import NotFoundError, ServiceUnavailableError
from app.llm.base import (
    CapabilityNotSupportedError,
    ChatMessage,
    ModelNotFoundError,
    ModelProvider,
    ModelProviderError,
    ProviderTimeoutError,
    ProviderUnavailableError,
    ToolCall,
)
from app.llm.capabilities import AgentMode, CapabilityCache, CapabilityReport
from app.models import Conversation, ConversationMessage
from app.models.enums import EntityType, MessageRole
from app.services.recurrence import get_zone
from app.services.search import SearchEngine

logger = logging.getLogger(__name__)

FALLBACK: dict[str, AgentMode] = {"tools": "json", "json": "chat_only"}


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
    reply: str
    mode: AgentMode
    model: str
    actions: list[AgentAction]
    recalled: list[RecalledItem] = []
    steps: int
    finished: bool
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
        """
        model = self.model
        tz = get_zone(timezone or self.settings.default_timezone)
        mode, _ = await self.resolve_mode()  # fails fast if the model is unusable
        await self.load_tools(session)
        conversation = await self._conversation(session, conversation_id, title or text)
        approval = self.settings.assistant_approval
        hold_writes = approval == "always" or (approval == "unattended" and unattended)
        history = await self._history(session, conversation.id)

        now = self.clock()
        snapshot = await build_snapshot(session, now, tz)
        memory = await recall(
            session,
            self.search,
            text,
            standing_limit=self.settings.assistant_context_memories,
            hit_limit=self.settings.assistant_context_hits,
            now=now,
        )
        user_turn = Turn(MessageRole.user, text, id=uuid.uuid4())
        ctx = ToolContext(
            session=session,
            tz=tz,
            now=now,
            search=self.search,
            conversation_id=conversation.id,
            conversation_title=conversation.title,
            message_id=user_turn.id,
            message_text=text,
            hold_writes=hold_writes,
            automation_id=automation_id,
        )

        new_turns: list[Turn] = [user_turn]
        actions: list[AgentAction] = []
        final: str | None = None
        error: str | None = None
        steps = 0

        while steps < self.settings.assistant_max_steps:
            specs = [] if mode == "chat_only" else self.registry.specs
            system = prompts.system_prompt(
                mode,
                snapshot.text,
                specs,
                writes=self.settings.assistant_allow_writes,
                auto_memory=self.settings.assistant_auto_memory,
                memory=memory.text,
                approval=hold_writes,
                unattended=unattended,
            )
            messages = [ChatMessage(role="system", content=system)] + render(
                history + new_turns, mode
            )
            steps += 1
            try:
                calls, answer = await self._step(mode, model, messages)
            except CapabilityNotSupportedError as exc:
                if mode not in FALLBACK:
                    raise model_error(exc, model) from exc
                logger.warning("Model %s rejected %s mode (%s); falling back", model, mode, exc)
                mode = FALLBACK[mode]
                steps -= 1
                continue
            except ModelProviderError as exc:
                if not actions:
                    raise model_error(exc, model) from exc
                # Keep what was already done; tell the user the run was cut short.
                error = model_error(exc, model).message
                break

            if not calls:
                final = answer
                break
            new_turns.append(
                Turn(
                    MessageRole.assistant,
                    calls=[{"name": c.name, "arguments": c.arguments} for c in calls],
                )
            )
            for call in calls:
                ok, outcome = await self.registry.execute(ctx, call.name, call.arguments)
                action = _action(call, ok, outcome)
                actions.append(action)
                new_turns.append(
                    Turn(
                        MessageRole.tool,
                        to_text(outcome.data),
                        calls=[action.model_dump(mode="json")],
                        tool_name=call.name,
                    )
                )

        finished = final is not None
        if final is None:
            final = _unfinished_reply(actions, error, self.settings.assistant_max_steps)
        elif not final.strip():
            final = (
                "Done." if any(a.ok for a in actions) else "(The model returned an empty reply.)"
            )
        new_turns.append(Turn(MessageRole.assistant, final, recalled=memory.items))

        await self._save(session, conversation, new_turns, model=model, mode=mode)
        return AgentReply(
            conversation_id=conversation.id,
            reply=final,
            mode=mode,
            model=model,
            actions=actions,
            recalled=[RecalledItem.model_validate(i) for i in memory.items],
            steps=steps,
            finished=finished,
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

    async def _history(self, session: AsyncSession, conversation_id: uuid.UUID) -> list[Turn]:
        limit = self.settings.assistant_history_messages
        if limit == 0:
            return []
        rows = list(
            await session.scalars(
                select(ConversationMessage)
                .where(ConversationMessage.conversation_id == conversation_id)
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


def _unfinished_reply(actions: list[AgentAction], error: str | None, max_steps: int) -> str:
    done = [a.summary for a in actions if a.ok and a.entity_id]
    head = error or f"I stopped after {max_steps} steps without finishing."
    if done:
        return head + " What I did: " + "; ".join(done) + "."
    return head
