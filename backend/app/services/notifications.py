"""The in-app inbox.

A notification is visible ("active") unless it was dismissed or is snoozed.
Snoozing hides it until the given time and marks it unread again, so it comes
back as new without any background job.
"""

import uuid
from datetime import datetime
from typing import Literal

from sqlalchemy import func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import InvalidDataError, NotFoundError
from app.models import Notification
from app.models.enums import EntityType, NotificationKind, NotificationStatus

View = Literal["active", "unread", "snoozed", "dismissed", "all"]


def notify(
    session: AsyncSession,
    *,
    kind: NotificationKind,
    title: str,
    body: str | None = None,
    entity_type: EntityType | None = None,
    entity_id: uuid.UUID | None = None,
    reminder_id: uuid.UUID | None = None,
    automation_id: uuid.UUID | None = None,
    approval_id: uuid.UUID | None = None,
    conversation_id: uuid.UUID | None = None,
) -> Notification:
    item = Notification(
        kind=kind,
        title=title[:500],
        body=body,
        entity_type=entity_type,
        entity_id=entity_id,
        reminder_id=reminder_id,
        automation_id=automation_id,
        approval_id=approval_id,
        conversation_id=conversation_id,
    )
    session.add(item)
    return item


def _not_snoozed(now: datetime):
    return or_(Notification.snoozed_until.is_(None), Notification.snoozed_until <= now)


def _view_clauses(view: View, now: datetime) -> list:
    if view == "active":
        return [Notification.status != NotificationStatus.dismissed, _not_snoozed(now)]
    if view == "unread":
        return [Notification.status == NotificationStatus.unread, _not_snoozed(now)]
    if view == "snoozed":
        return [
            Notification.status != NotificationStatus.dismissed,
            Notification.snoozed_until > now,
        ]
    if view == "dismissed":
        return [Notification.status == NotificationStatus.dismissed]
    return []


async def list_notifications(
    session: AsyncSession,
    *,
    view: View,
    now: datetime,
    kind: NotificationKind | None = None,
    limit: int = 50,
    offset: int = 0,
) -> tuple[list[Notification], int]:
    clauses = _view_clauses(view, now)
    if kind is not None:
        clauses.append(Notification.kind == kind)
    total = (
        await session.execute(select(func.count(Notification.id)).where(*clauses))
    ).scalar_one()
    # Newest first; a snoozed item that came back sorts by when it came back.
    shown_at = func.coalesce(Notification.snoozed_until, Notification.created_at)
    rows = await session.scalars(
        select(Notification)
        .where(*clauses)
        .order_by(shown_at.desc(), Notification.id)
        .limit(limit)
        .offset(offset)
    )
    return list(rows), total


async def unread_count(session: AsyncSession, now: datetime) -> int:
    """Unread items, not counting approval requests (counted as pending approvals)."""
    return (
        await session.execute(
            select(func.count(Notification.id)).where(
                *_view_clauses("unread", now), Notification.kind != NotificationKind.approval
            )
        )
    ).scalar_one()


async def get(session: AsyncSession, ident: uuid.UUID) -> Notification:
    item = await session.get(Notification, ident)
    if item is None:
        raise NotFoundError(f"notification {ident} not found")
    return item


async def mark(
    session: AsyncSession, ident: uuid.UUID, status: NotificationStatus, now: datetime
) -> Notification:
    item = await get(session, ident)
    item.status = status
    if status == NotificationStatus.unread:
        item.read_at = None
    elif item.read_at is None:
        item.read_at = now
    if status == NotificationStatus.dismissed:
        item.snoozed_until = None
    await session.flush()
    return item


async def snooze(
    session: AsyncSession, ident: uuid.UUID, until: datetime, now: datetime
) -> Notification:
    if until <= now:
        raise InvalidDataError("until: snooze until a time in the future")
    item = await get(session, ident)
    item.snoozed_until = until
    item.status = NotificationStatus.unread
    item.read_at = None
    await session.flush()
    return item


async def mark_all_read(session: AsyncSession, now: datetime) -> int:
    result = await session.execute(
        update(Notification)
        .where(*_view_clauses("unread", now))
        .values(status=NotificationStatus.read, read_at=now)
    )
    return result.rowcount or 0


async def close_for_approval(session: AsyncSession, approval_id: uuid.UUID, now: datetime) -> None:
    """Once an approval is decided its inbox item has served its purpose."""
    await session.execute(
        update(Notification)
        .where(
            Notification.approval_id == approval_id,
            Notification.status == NotificationStatus.unread,
        )
        .values(status=NotificationStatus.read, read_at=now)
    )
