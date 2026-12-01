"""Assistant endpoints.

    GET    /api/assistant/status                  configured model, mode, capability results, tools
    POST   /api/assistant/capabilities/test       (re)run the live capability tests
    POST   /api/assistant/chat                    send a message; returns reply and actions taken
    GET    /api/assistant/conversations           list conversations, newest first
    GET    /api/assistant/conversations/{id}      one conversation with every message
    DELETE /api/assistant/conversations/{id}      delete a conversation (not the changes it made)

Model problems (Ollama down, model missing, timeout) are 503s with a code
saying which, e.g. `model_not_installed`, and a message saying how to fix it.
"""

import logging
import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request, Response, status
from sqlalchemy import func, select
from sqlalchemy.orm import selectinload

from app.agent.assistant import AgentReply, Assistant
from app.api.entities import SessionDep
from app.core.errors import NotFoundError
from app.models import Conversation
from app.schemas.assistant import (
    AssistantStatus,
    ChatRequest,
    ConversationDetail,
    ConversationFilters,
    ConversationRead,
    ToolInfo,
)
from app.schemas.common import Page

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/assistant", tags=["assistant"])


def get_assistant(request: Request) -> Assistant:
    state = request.app.state
    return Assistant(state.model_provider, state.settings, state.capabilities)


AssistantDep = Annotated[Assistant, Depends(get_assistant)]


def _status(assistant: Assistant) -> AssistantStatus:
    settings = assistant.settings
    model = settings.model_chat
    report = assistant.capabilities.get(model) if model else None
    if settings.assistant_mode != "auto":
        mode = settings.assistant_mode
    else:
        mode = report.recommended_mode if report else None
    return AssistantStatus(
        model=model,
        mode_setting=settings.assistant_mode,
        mode=mode if model else None,
        capabilities=report,
        allow_writes=settings.assistant_allow_writes,
        auto_memory=settings.assistant_auto_memory,
        tools=[
            ToolInfo(
                name=t.name,
                description=t.description,
                permission=t.permission.value,
                origin=t.origin,
            )
            for t in assistant.registry.tools.values()
        ],
    )


async def _load_tools(session, assistant: Assistant) -> None:
    # The status must work without a database too: fall back to built-in tools.
    try:
        await assistant.load_tools(session)
    except Exception:  # noqa: BLE001
        logger.warning("Could not load integration tools", exc_info=True)


@router.get("/status", response_model=AssistantStatus)
async def assistant_status(session: SessionDep, assistant: AssistantDep) -> AssistantStatus:
    await _load_tools(session, assistant)
    return _status(assistant)


@router.post("/capabilities/test", response_model=AssistantStatus)
async def test_capabilities(session: SessionDep, assistant: AssistantDep) -> AssistantStatus:
    await assistant.test_capabilities()
    await _load_tools(session, assistant)
    return _status(assistant)


@router.post("/chat", response_model=AgentReply)
async def chat(session: SessionDep, assistant: AssistantDep, body: ChatRequest) -> AgentReply:
    reply = await assistant.chat(
        session, body.message, conversation_id=body.conversation_id, timezone=body.timezone
    )
    await session.commit()
    return reply


@router.get("/conversations", response_model=Page[ConversationRead])
async def list_conversations(
    session: SessionDep, filters: Annotated[ConversationFilters, Query()]
) -> Page[ConversationRead]:
    stmt = select(Conversation)
    if filters.q:
        stmt = stmt.where(Conversation.title.ilike(f"%{filters.q}%"))
    total = (await session.execute(select(func.count()).select_from(stmt.subquery()))).scalar_one()
    rows = await session.scalars(
        stmt.order_by(Conversation.updated_at.desc(), Conversation.id)
        .limit(filters.limit)
        .offset(filters.offset)
    )
    return Page[ConversationRead](
        items=[ConversationRead.model_validate(r) for r in rows],
        total=total,
        limit=filters.limit,
        offset=filters.offset,
    )


async def _load(session, conversation_id: uuid.UUID) -> Conversation:
    conversation = await session.scalar(
        select(Conversation)
        .where(Conversation.id == conversation_id)
        .options(selectinload(Conversation.messages))
    )
    if conversation is None:
        raise NotFoundError(f"conversation {conversation_id} not found")
    return conversation


@router.get("/conversations/{conversation_id}", response_model=ConversationDetail)
async def get_conversation(session: SessionDep, conversation_id: uuid.UUID):
    return await _load(session, conversation_id)


@router.delete("/conversations/{conversation_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_conversation(session: SessionDep, conversation_id: uuid.UUID) -> Response:
    await session.delete(await _load(session, conversation_id))
    await session.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)
