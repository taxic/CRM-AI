"""Automation endpoints (Phase 6).

Reminders
GET    /api/reminders                    list (filters: status, source, entity, time range)
POST   /api/reminders                    add a custom reminder              -> 201
GET    /api/reminders/{id}
PATCH  /api/reminders/{id}               change time/title/note, or cancel (status)
DELETE /api/reminders/{id}               delete a custom reminder           -> 204

Inbox
GET    /api/notifications                view=active|unread|snoozed|dismissed|all
GET    /api/notifications/count          unread items and pending approvals (for the bell)
POST   /api/notifications/read-all
POST   /api/notifications/{id}/read | /unread | /dismiss
POST   /api/notifications/{id}/snooze    {"minutes": 60} or {"until": "..."}

Automations
GET    /api/automations                  list
POST   /api/automations                  create                             -> 201
GET    /api/automations/{id}
PATCH  /api/automations/{id}
DELETE /api/automations/{id}                                                -> 204
POST   /api/automations/{id}/run         queue a run now (the worker picks it up)
GET    /api/automations/{id}/runs        run history

Approvals
GET    /api/approvals                    status=pending (default)|approved|rejected|failed
GET    /api/approvals/{id}
POST   /api/approvals/{id}/approve       carry out the held action
POST   /api/approvals/{id}/reject

Worker
GET    /api/worker                       is the worker running, which jobs
GET    /api/worker/runs                  job run history (filters: job, automation, status)
"""

import uuid
from datetime import UTC, datetime, timedelta
from typing import Annotated

from fastapi import APIRouter, Query, Request, Response, status
from sqlalchemy import func, select

from app.agent import approvals as approval_service
from app.api.entities import SessionDep
from app.models import Approval, JobRun, WorkerHeartbeat
from app.models.enums import Actor, NotificationStatus
from app.schemas.automation import (
    ApprovalFilters,
    ApprovalRead,
    AutomationCreate,
    AutomationFilters,
    AutomationRead,
    AutomationUpdate,
    JobRunFilters,
    JobRunRead,
    MarkAllResult,
    NotificationCount,
    NotificationFilters,
    NotificationRead,
    ReminderCreate,
    ReminderFilters,
    ReminderRead,
    ReminderUpdate,
    SnoozeRequest,
    WorkerStatus,
)
from app.schemas.common import Page
from app.services import automations as automation_service
from app.services import notifications as inbox
from app.services import reminders as reminder_service
from app.services.search import SearchEngine
from app.worker.service import HEARTBEAT_NAME, job_intervals

API_ACTOR = Actor.user


def now() -> datetime:
    return datetime.now(UTC)


# --- reminders ------------------------------------------------------------------

reminders = APIRouter(prefix="/api/reminders", tags=["reminders"])


@reminders.get("", response_model=Page[ReminderRead])
async def list_reminders(session: SessionDep, filters: Annotated[ReminderFilters, Query()]):
    items, total = await reminder_service.list_reminders(session, filters)
    return Page[ReminderRead](
        items=[ReminderRead.model_validate(r) for r in items],
        total=total,
        limit=filters.limit,
        offset=filters.offset,
    )


@reminders.post("", response_model=ReminderRead, status_code=status.HTTP_201_CREATED)
async def create_reminder(session: SessionDep, body: ReminderCreate):
    r = await reminder_service.create(session, body, API_ACTOR)
    await session.commit()
    return r


@reminders.get("/{reminder_id}", response_model=ReminderRead)
async def get_reminder(session: SessionDep, reminder_id: uuid.UUID):
    return await reminder_service.get(session, reminder_id)


@reminders.patch("/{reminder_id}", response_model=ReminderRead)
async def update_reminder(session: SessionDep, reminder_id: uuid.UUID, body: ReminderUpdate):
    r = await reminder_service.update(session, reminder_id, body, API_ACTOR)
    await session.commit()
    return r


@reminders.delete("/{reminder_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_reminder(session: SessionDep, reminder_id: uuid.UUID) -> Response:
    await reminder_service.delete_reminder(session, reminder_id, API_ACTOR)
    await session.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# --- inbox ----------------------------------------------------------------------

notifications = APIRouter(prefix="/api/notifications", tags=["inbox"])


@notifications.get("", response_model=Page[NotificationRead])
async def list_notifications(session: SessionDep, filters: Annotated[NotificationFilters, Query()]):
    items, total = await inbox.list_notifications(
        session,
        view=filters.view,
        now=now(),
        kind=filters.kind,
        limit=filters.limit,
        offset=filters.offset,
    )
    return Page[NotificationRead](
        items=[NotificationRead.model_validate(n) for n in items],
        total=total,
        limit=filters.limit,
        offset=filters.offset,
    )


@notifications.get("/count", response_model=NotificationCount)
async def count(session: SessionDep):
    return NotificationCount(
        unread=await inbox.unread_count(session, now()),
        pending_approvals=await approval_service.pending_count(session),
    )


@notifications.post("/read-all", response_model=MarkAllResult)
async def read_all(session: SessionDep):
    updated = await inbox.mark_all_read(session, now())
    await session.commit()
    return MarkAllResult(updated=updated)


def _mark_route(path: str, new_status: NotificationStatus):
    @notifications.post(f"/{{notification_id}}/{path}", response_model=NotificationRead)
    async def mark(session: SessionDep, notification_id: uuid.UUID):
        item = await inbox.mark(session, notification_id, new_status, now())
        await session.commit()
        return item

    mark.__name__ = f"mark_{path}"
    return mark


_mark_route("read", NotificationStatus.read)
_mark_route("unread", NotificationStatus.unread)
_mark_route("dismiss", NotificationStatus.dismissed)


@notifications.post("/{notification_id}/snooze", response_model=NotificationRead)
async def snooze(session: SessionDep, notification_id: uuid.UUID, body: SnoozeRequest):
    current = now()
    until = body.until or current + timedelta(minutes=body.minutes or 0)
    item = await inbox.snooze(session, notification_id, until, current)
    await session.commit()
    return item


# --- automations --------------------------------------------------------------------

automations = APIRouter(prefix="/api/automations", tags=["automations"])


@automations.get("", response_model=Page[AutomationRead])
async def list_automations(session: SessionDep, filters: Annotated[AutomationFilters, Query()]):
    items, total = await automation_service.list_automations(session, filters)
    return Page[AutomationRead](
        items=[AutomationRead.model_validate(a) for a in items],
        total=total,
        limit=filters.limit,
        offset=filters.offset,
    )


@automations.post("", response_model=AutomationRead, status_code=status.HTTP_201_CREATED)
async def create_automation(session: SessionDep, body: AutomationCreate):
    a = await automation_service.create(session, body, API_ACTOR, now())
    await session.commit()
    return a


@automations.get("/{automation_id}", response_model=AutomationRead)
async def get_automation(session: SessionDep, automation_id: uuid.UUID):
    return await automation_service.get(session, automation_id)


@automations.patch("/{automation_id}", response_model=AutomationRead)
async def update_automation(session: SessionDep, automation_id: uuid.UUID, body: AutomationUpdate):
    a = await automation_service.update(session, automation_id, body, API_ACTOR, now())
    await session.commit()
    return a


@automations.delete("/{automation_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_automation(session: SessionDep, automation_id: uuid.UUID) -> Response:
    await automation_service.delete(session, automation_id, API_ACTOR)
    await session.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@automations.post("/{automation_id}/run", response_model=AutomationRead)
async def run_automation(session: SessionDep, automation_id: uuid.UUID):
    a = await automation_service.queue_run(session, automation_id, now())
    await session.commit()
    return a


@automations.get("/{automation_id}/runs", response_model=Page[JobRunRead])
async def automation_runs(
    session: SessionDep,
    automation_id: uuid.UUID,
    limit: Annotated[int, Query(ge=1, le=200)] = 20,
):
    await automation_service.get(session, automation_id)
    return await _runs(session, JobRunFilters(automation_id=automation_id, limit=limit))


# --- approvals ------------------------------------------------------------------------

approvals = APIRouter(prefix="/api/approvals", tags=["approvals"])


@approvals.get("", response_model=Page[ApprovalRead])
async def list_approvals(session: SessionDep, filters: Annotated[ApprovalFilters, Query()]):
    clauses = [] if filters.status == "all" else [Approval.status == filters.status]
    total = (await session.execute(select(func.count(Approval.id)).where(*clauses))).scalar_one()
    rows = await session.scalars(
        select(Approval)
        .where(*clauses)
        .order_by(Approval.created_at.desc(), Approval.id)
        .limit(filters.limit)
        .offset(filters.offset)
    )
    return Page[ApprovalRead](
        items=[ApprovalRead.model_validate(a) for a in rows],
        total=total,
        limit=filters.limit,
        offset=filters.offset,
    )


@approvals.get("/{approval_id}", response_model=ApprovalRead)
async def get_approval(session: SessionDep, approval_id: uuid.UUID):
    return await approval_service.get(session, approval_id)


@approvals.post("/{approval_id}/approve", response_model=ApprovalRead)
async def approve(session: SessionDep, request: Request, approval_id: uuid.UUID):
    state = request.app.state
    approval = await approval_service.approve(
        session,
        approval_id,
        search=SearchEngine(state.model_provider, state.settings),
        now=now(),
        settings=state.settings,
    )
    await session.commit()
    return approval


@approvals.post("/{approval_id}/reject", response_model=ApprovalRead)
async def reject(session: SessionDep, approval_id: uuid.UUID):
    approval = await approval_service.reject(session, approval_id, now=now())
    await session.commit()
    return approval


# --- worker ---------------------------------------------------------------------------

worker = APIRouter(prefix="/api/worker", tags=["worker"])


async def worker_status(session, settings, current: datetime) -> WorkerStatus:
    jobs = [name for name, _ in job_intervals(settings)]
    beat = await session.get(WorkerHeartbeat, HEARTBEAT_NAME)
    common = dict(
        in_api=settings.worker_in_api, tick_seconds=settings.worker_tick_seconds, jobs=jobs
    )
    if beat is None:
        return WorkerStatus(
            status="not_running",
            detail="The worker has never run. Start it with `docker compose up -d` "
            "(service `worker`), or set WORKER_IN_API=true.",
            **common,
        )
    stale_after = timedelta(seconds=max(3 * settings.worker_tick_seconds, 90))
    fresh = current - beat.last_seen_at <= stale_after
    return WorkerStatus(
        status="ok" if fresh else "stale",
        host=beat.host,
        version=beat.version,
        started_at=beat.started_at,
        last_seen_at=beat.last_seen_at,
        detail=None
        if fresh
        else "The worker has not checked in lately. Reminders and automations are paused "
        "until it runs again; check `docker compose ps` and `docker compose logs worker`.",
        **common,
    )


@worker.get("", response_model=WorkerStatus)
async def get_worker(session: SessionDep, request: Request):
    return await worker_status(session, request.app.state.settings, now())


async def _runs(session, filters: JobRunFilters) -> Page[JobRunRead]:
    clauses = []
    if filters.job:
        clauses.append(JobRun.job == filters.job)
    if filters.automation_id:
        clauses.append(JobRun.automation_id == filters.automation_id)
    if filters.status:
        clauses.append(JobRun.status == filters.status)
    total = (await session.execute(select(func.count(JobRun.id)).where(*clauses))).scalar_one()
    rows = await session.scalars(
        select(JobRun)
        .where(*clauses)
        .order_by(JobRun.started_at.desc(), JobRun.attempt.desc(), JobRun.id)
        .limit(filters.limit)
        .offset(filters.offset)
    )
    return Page[JobRunRead](
        items=[JobRunRead.model_validate(r) for r in rows],
        total=total,
        limit=filters.limit,
        offset=filters.offset,
    )


@worker.get("/runs", response_model=Page[JobRunRead])
async def job_runs(session: SessionDep, filters: Annotated[JobRunFilters, Query()]):
    return await _runs(session, filters)


routers = [reminders, notifications, automations, approvals, worker]
