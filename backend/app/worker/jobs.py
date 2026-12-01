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

from sqlalchemy import delete, select

from app.agent.assistant import Assistant
from app.core.config import Settings
from app.core.errors import AppError
from app.db.session import Database
from app.llm.base import ModelProvider, ModelProviderError
from app.llm.capabilities import CapabilityCache
from app.models import Automation, JobRun
from app.models.enums import AutomationAction, JobStatus, NotificationKind
from app.services import reminders
from app.services.automations import compute_next
from app.services.notifications import notify
from app.services.recurrence import get_zone
from app.services.search import SearchEngine, provider_problem

logger = logging.getLogger(__name__)

AUTOMATION_BATCH = 20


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
