"""The background jobs.

Each job opens its own database session and commits its own work. A job
returns a one-line summary when it did something (recorded in the run
history) or None when there was nothing to do (not recorded, so the history
is not flooded with idle ticks). Errors propagate to the runner, which
records them and retries.

Automations are the exception: each run of an automation is recorded on its
own, and a failed run is retried later by moving its `next_run_at`, so one
slow or failing automation never holds up reminders or the others.
"""

import logging
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta

from sqlalchemy import delete, or_, select

from app.agent.assistant import Assistant
from app.core.config import Settings
from app.core.errors import AppError
from app.db.session import Database
from app.integrations import google_sync
from app.integrations.google import GoogleAuthError
from app.llm.base import ModelProvider, ModelProviderError
from app.llm.capabilities import CapabilityCache
from app.models import AgentRun, Approval, Automation, Conversation, Integration, JobRun
from app.models.enums import (
    AgentRunStatus,
    ApprovalStatus,
    AutomationAction,
    IntegrationKind,
    IntegrationStatus,
    JobStatus,
    NotificationKind,
)
from app.services import briefing as briefing_service
from app.services import reminders
from app.services import suggestions as suggestion_service
from app.services.automations import compute_next
from app.services.notifications import notify
from app.services.recurrence import get_zone
from app.services.search import SearchEngine, provider_problem

logger = logging.getLogger(__name__)

AUTOMATION_BATCH = 20
INTEGRATION_BATCH = 10


def retry_delay(settings: Settings, attempt: int) -> timedelta:
    """Wait before attempt `attempt + 1`: base, 3x base, 9x base..."""
    return timedelta(seconds=settings.job_retry_base_seconds * 3 ** (attempt - 1))


def error_text(exc: BaseException) -> str:
    if isinstance(exc, AppError):
        return exc.message
    text = str(exc).strip()
    return f"{exc.__class__.__name__}: {text}" if text else exc.__class__.__name__


@dataclass
class Jobs:
    settings: Settings
    db: Database
    provider: ModelProvider
    capabilities: CapabilityCache
    clock: Callable[[], datetime]

    # --- reminders ------------------------------------------------------------

    async def reminders(self) -> str | None:
        async with self.db.sessionmaker() as session:
            result = await reminders.tick(session, self.settings, self.clock())
            await session.commit()
        return result.summary()

    # --- search index ---------------------------------------------------------

    async def index(self) -> str | None:
        engine = SearchEngine(self.provider, self.settings)
        if not engine.model:
            return None
        embedded = 0
        step = self.settings.search_embed_batch * 4
        async with self.db.sessionmaker() as session:
            while embedded < self.settings.indexer_max_records:
                try:
                    done = await engine.sync(
                        session, min(step, self.settings.indexer_max_records - embedded)
                    )
                except ModelProviderError as exc:
                    await session.commit()  # keep what was indexed before the failure
                    raise RuntimeError(provider_problem(exc, engine.model)) from exc
                await session.commit()
                embedded += done.embedded
                if done.embedded + done.unchanged < step:
                    break
        return f"Indexed {embedded} record{'s' if embedded != 1 else ''}" if embedded else None

    # --- housekeeping -----------------------------------------------------------

    async def housekeeping(self) -> str | None:
        cutoff = self.clock() - timedelta(days=self.settings.job_history_days)
        async with self.db.sessionmaker() as session:
            result = await session.execute(delete(JobRun).where(JobRun.started_at < cutoff))
            # Finished assistant runs (their messages stay in the conversation).
            await session.execute(
                delete(AgentRun).where(
                    AgentRun.status.in_([AgentRunStatus.done, AgentRunStatus.failed]),
                    AgentRun.updated_at < cutoff,
                )
            )
            await session.commit()
        removed = result.rowcount or 0
        return f"Removed {removed} old job runs" if removed else None

    # --- automations ------------------------------------------------------------

    async def automations(self) -> str | None:
        now = self.clock()
        async with self.db.sessionmaker() as session:
            due = list(
                await session.scalars(
                    select(Automation.id)
                    .where(Automation.next_run_at.is_not(None), Automation.next_run_at <= now)
                    .order_by(Automation.next_run_at, Automation.id)
                    .limit(AUTOMATION_BATCH)
                )
            )
        for automation_id in due:
            await self.run_automation(automation_id)
        # Each run is recorded on its own; the tick itself needs no record.
        return None

    async def run_automation(self, automation_id) -> bool:
        """Run one due automation. Never raises; returns whether it ran."""
        started = self.clock()
        async with self.db.sessionmaker() as session:
            a = await session.scalar(
                select(Automation)
                .where(Automation.id == automation_id)
                .with_for_update(skip_locked=True)
            )
            if a is None or a.next_run_at is None or a.next_run_at > started:
                return False  # changed or taken meanwhile
            attempt = a.retry_count + 1
            name = a.name
            try:
                summary = await self._perform(session, a, started)
            except Exception as exc:  # noqa: BLE001 - every failure is recorded
                await session.rollback()
                logger.warning("Automation %r failed (attempt %s): %s", name, attempt, exc)
                await self._failed(automation_id, attempt, started, error_text(exc))
                return True
            now = self.clock()
            a.last_run_at = now
            a.last_status = JobStatus.succeeded
            a.last_error = None
            a.retry_count = 0
            a.next_run_at = compute_next(a, max(now, started))
            session.add(
                JobRun(
                    job="automation",
                    automation_id=a.id,
                    started_at=started,
                    finished_at=now,
                    status=JobStatus.succeeded,
                    attempt=attempt,
                    summary=summary,
                )
            )
            await session.commit()
            logger.info("Automation %r ran: %s", name, summary)
            return True

    async def _perform(self, session, a: Automation, now: datetime) -> str:
        if a.action == AutomationAction.notify:
            notify(
                session,
                kind=NotificationKind.automation,
                title=a.name,
                body=a.message,
                automation_id=a.id,
            )
            return "Posted the message to the inbox"

        if a.action == AutomationAction.briefing:
            tz = get_zone(a.timezone)
            b = await briefing_service.generate(
                session, self.settings, self.provider, now, tz, with_summary=True
            )
            body = b.summary or briefing_service.as_text(b.content, tz)
            if b.summary:
                body += "\n\nThe full briefing is on the Today page."
            notify(
                session, kind=NotificationKind.briefing, title=a.name, body=body, automation_id=a.id
            )
            return "Posted the briefing" + (" (with summary)" if b.summary else "")

        assistant = Assistant(self.provider, self.settings, self.capabilities, clock=self.clock)
        local_day = now.astimezone(get_zone(a.timezone)).strftime("%a %d %b %H:%M")
        reply = await assistant.chat(
            session,
            a.message,
            timezone=a.timezone,
            unattended=True,
            automation_id=a.id,
            title=f"{a.name} · {local_day}",
        )
        held = sum(1 for x in reply.actions if x.approval_id)
        done = sum(1 for x in reply.actions if x.ok and not x.approval_id and x.entity_id)
        body = reply.reply
        if held:
            body += (
                f"\n\n{held} proposed change{'s' if held != 1 else ''} "
                f"{'are' if held != 1 else 'is'} waiting for your approval."
            )
        notify(
            session,
            kind=NotificationKind.automation,
            title=a.name,
            body=body,
            automation_id=a.id,
            conversation_id=reply.conversation_id,
        )
        parts = ["Assistant answered"]
        if done:
            parts.append(f"{done} change{'s' if done != 1 else ''} made")
        if held:
            parts.append(f"{held} waiting for approval")
        if reply.error:
            parts.append(f"cut short: {reply.error}")
        return ", ".join(parts)

    async def _failed(self, automation_id, attempt: int, started: datetime, error: str) -> None:
        now = self.clock()
        async with self.db.sessionmaker() as session:
            a = await session.get(Automation, automation_id)
            if a is None:
                return
            final = attempt >= self.settings.job_max_attempts
            a.last_run_at = now
            a.last_error = error
            if final:
                a.last_status = JobStatus.failed
                a.retry_count = 0
                a.next_run_at = compute_next(a, max(now, started))
                notify(
                    session,
                    kind=NotificationKind.system,
                    title=f"Automation '{a.name}' failed",
                    body=f"It failed {attempt} time{'s' if attempt != 1 else ''} in a row. "
                    f"Last error: {error}",
                    automation_id=a.id,
                )
            else:
                a.last_status = JobStatus.retrying
                a.retry_count = attempt
                a.next_run_at = now + retry_delay(self.settings, attempt)
            session.add(
                JobRun(
                    job="automation",
                    automation_id=a.id,
                    started_at=started,
                    finished_at=now,
                    status=JobStatus.failed if final else JobStatus.retrying,
                    attempt=attempt,
                    error=error[:2000],
                )
            )
            await session.commit()

    # --- follow-ups -------------------------------------------------------------------

    async def follow_ups(self) -> str | None:
        async with self.db.sessionmaker() as session:
            result = await suggestion_service.detect(
                session, self.settings, self.provider, self.clock()
            )
            await session.commit()
        return result.summary()

    # --- paused assistant runs ------------------------------------------------------

    async def agent_runs(self) -> str | None:
        """Resume assistant runs whose approvals have all been decided."""
        now = self.clock()
        pending = (
            select(Approval.id)
            .where(Approval.run_id == AgentRun.id, Approval.status == ApprovalStatus.pending)
            .exists()
        )
        async with self.db.sessionmaker() as session:
            ready = list(
                await session.scalars(
                    select(AgentRun.id)
                    .where(
                        AgentRun.status == AgentRunStatus.waiting,
                        ~pending,
                        or_(AgentRun.next_attempt_at.is_(None), AgentRun.next_attempt_at <= now),
                    )
                    .order_by(AgentRun.updated_at, AgentRun.id)
                    .limit(AUTOMATION_BATCH)
                )
            )
        resumed = 0
        for run_id in ready:
            resumed += await self.resume_run(run_id)
        return (
            f"Continued {resumed} assistant run{'s' if resumed != 1 else ''}" if resumed else None
        )

    async def resume_run(self, run_id) -> bool:
        """Resume one run. Never raises; returns whether it continued."""
        assistant = Assistant(self.provider, self.settings, self.capabilities, clock=self.clock)
        async with self.db.sessionmaker() as session:
            try:
                reply = await assistant.resume(session, run_id)
                if reply is None:
                    await session.commit()
                    return False
                run = await session.get(AgentRun, run_id)
                run.failures = 0
                run.next_attempt_at = None
                title = await session.scalar(
                    select(Conversation.title).where(Conversation.id == reply.conversation_id)
                )
                body = reply.reply
                if reply.waiting_for_approval:
                    body += "\n\nIt proposed more changes, waiting for your approval."
                notify(
                    session,
                    kind=NotificationKind.assistant,
                    title=f"Assistant continued: {title or 'your request'}",
                    body=body,
                    automation_id=run.automation_id,
                    conversation_id=reply.conversation_id,
                )
                await session.commit()
                return True
            except Exception as exc:  # noqa: BLE001 - recorded, retried, then given up
                await session.rollback()
                error = error_text(exc)
                logger.warning("Resuming assistant run %s failed: %s", run_id, error)
            run = await session.get(AgentRun, run_id)
            if run is None:
                return False
            run.failures += 1
            run.error = error[:2000]
            if run.failures >= self.settings.job_max_attempts:
                run.status = AgentRunStatus.failed
                notify(
                    session,
                    kind=NotificationKind.system,
                    title="The assistant could not continue after your approval",
                    body=f"Your decisions were carried out, but the follow-up failed: {error}",
                    conversation_id=run.conversation_id,
                )
            else:
                run.next_attempt_at = self.clock() + retry_delay(self.settings, run.failures)
            await session.commit()
            return False

    # --- integrations -------------------------------------------------------------

    async def integrations(self) -> str | None:
        now = self.clock()
        async with self.db.sessionmaker() as session:
            due = list(
                await session.scalars(
                    select(Integration.id)
                    .where(
                        Integration.kind == IntegrationKind.google,
                        Integration.enabled.is_(True),
                        Integration.status.in_(
                            [IntegrationStatus.connected, IntegrationStatus.error]
                        ),
                        Integration.next_sync_at.is_not(None),
                        Integration.next_sync_at <= now,
                    )
                    .order_by(Integration.next_sync_at, Integration.id)
                    .limit(INTEGRATION_BATCH)
                )
            )
        for integration_id in due:
            await self.sync_integration(integration_id)
        return None

    async def sync_integration(self, integration_id) -> bool:
        """Sync one due integration. Never raises; each sync is recorded on its own."""
        started = self.clock()
        every = timedelta(minutes=self.settings.integration_sync_minutes)
        async with self.db.sessionmaker() as session:
            integration = await session.scalar(
                select(Integration)
                .where(Integration.id == integration_id)
                .with_for_update(skip_locked=True)
            )
            if (
                integration is None
                or integration.next_sync_at is None
                or integration.next_sync_at > started
            ):
                return False
            failures = int((integration.state or {}).get("failures") or 0)
            try:
                result = await google_sync.sync(session, self.settings, integration, started)
            except Exception as exc:  # noqa: BLE001 - every failure is recorded
                await session.rollback()
                error = error_text(exc)
                logger.warning("Sync of integration %s failed: %s", integration_id, error)
                await self._sync_failed(
                    integration_id, started, error, failures + 1, isinstance(exc, GoogleAuthError)
                )
                return True
            now = self.clock()
            integration.last_sync_at = now
            integration.next_sync_at = now + every
            integration.status = IntegrationStatus.connected
            notes = "; ".join(result.notes[:5]) or None
            integration.last_error = None
            integration.state = {**(integration.state or {}), "failures": 0, "notes": notes}
            summary = result.summary()
            if summary or failures:
                session.add(
                    JobRun(
                        job="integration-sync",
                        integration_id=integration_id,
                        started_at=started,
                        finished_at=now,
                        status=JobStatus.succeeded,
                        attempt=failures + 1,
                        summary=f"{integration.name}: {summary or 'up to date'}",
                    )
                )
            await session.commit()
            if summary:
                logger.info("Synced %s: %s", integration.name, summary)
            return True

    async def _sync_failed(
        self, integration_id, started: datetime, error: str, failures: int, auth: bool
    ) -> None:
        now = self.clock()
        async with self.db.sessionmaker() as session:
            integration = await session.get(Integration, integration_id)
            if integration is None:
                return
            integration.last_error = error[:2000]
            integration.state = {**(integration.state or {}), "failures": failures}
            if auth:
                # Nothing will work until the user signs in again.
                integration.status = IntegrationStatus.needs_auth
                integration.next_sync_at = None
                notify(
                    session,
                    kind=NotificationKind.system,
                    title=f"{integration.name} needs you to sign in again",
                    body=error[:1000],
                )
            else:
                integration.status = IntegrationStatus.error
                every = timedelta(minutes=self.settings.integration_sync_minutes)
                integration.next_sync_at = now + min(every, retry_delay(self.settings, failures))
            session.add(
                JobRun(
                    job="integration-sync",
                    integration_id=integration_id,
                    started_at=started,
                    finished_at=now,
                    status=JobStatus.failed,
                    attempt=failures,
                    error=error[:2000],
                )
            )
            await session.commit()
