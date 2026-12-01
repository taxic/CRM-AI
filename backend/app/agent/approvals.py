"""Approving or rejecting assistant actions that were held for approval.

An approval stores the tool and its validated arguments. Approving runs the
same tool through the same registry (acting as the assistant, audited as
usual), so an approved change is exactly what the assistant proposed. If the
world changed in the meantime (the task was deleted, say), the approval is
marked failed with the reason and nothing is changed.
"""

import uuid
from datetime import datetime

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agent.tools import ToolContext, ToolRegistry
from app.core.config import Settings
from app.core.errors import AppError, NotFoundError
from app.models import Approval, Conversation
from app.models.enums import ApprovalStatus
from app.services.notifications import close_for_approval
from app.services.recurrence import get_zone
from app.services.search import SearchEngine


class AlreadyDecidedError(AppError):
    status_code = 409
    code = "already_decided"


async def get(session: AsyncSession, ident: uuid.UUID, *, lock: bool = False) -> Approval:
    stmt = select(Approval).where(Approval.id == ident)
    if lock:
        stmt = stmt.with_for_update()
    approval = await session.scalar(stmt)
    if approval is None:
        raise NotFoundError(f"approval {ident} not found")
    return approval


def _check_pending(approval: Approval) -> None:
    if approval.status != ApprovalStatus.pending:
        raise AlreadyDecidedError(f"This action was already {approval.status.value}")


async def approve(
    session: AsyncSession,
    ident: uuid.UUID,
    *,
    search: SearchEngine | None,
    now: datetime,
    settings: Settings | None = None,
) -> Approval:
    approval = await get(session, ident, lock=True)
    _check_pending(approval)
    # Every write tool, even if writes were turned off after it was proposed:
    # the user is the one deciding now.
    registry = (
        await ToolRegistry.load(session, settings, allow_writes=True)
        if settings is not None
        else ToolRegistry.default(allow_writes=True)
    )
    title = None
    if approval.conversation_id:
        title = await session.scalar(
            select(Conversation.title).where(Conversation.id == approval.conversation_id)
        )
    ctx = ToolContext(
        session=session,
        tz=get_zone(approval.timezone),
        now=now,
        search=search,
        conversation_id=approval.conversation_id,
        conversation_title=title,
        automation_id=approval.automation_id,
    )
    ok, outcome = await registry.execute(ctx, approval.tool, dict(approval.arguments))
    approval.decided_at = now
    if ok:
        approval.status = ApprovalStatus.approved
        approval.result_summary = outcome.summary
        approval.entity_type = outcome.entity_type
        approval.entity_id = outcome.entity_id
    else:
        approval.status = ApprovalStatus.failed
        approval.error = (outcome.data or {}).get("error") or outcome.summary
    await close_for_approval(session, approval.id, now)
    await session.flush()
    return approval


async def reject(session: AsyncSession, ident: uuid.UUID, *, now: datetime) -> Approval:
    approval = await get(session, ident, lock=True)
    _check_pending(approval)
    approval.status = ApprovalStatus.rejected
    approval.decided_at = now
    await close_for_approval(session, approval.id, now)
    await session.flush()
    return approval


async def pending_count(session: AsyncSession) -> int:
    return (
        await session.execute(
            select(func.count(Approval.id)).where(Approval.status == ApprovalStatus.pending)
        )
    ).scalar_one()
