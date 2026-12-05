"""The background worker: APScheduler running the jobs in app/worker/jobs.py.

One active worker
    Before scheduling anything, the worker takes a PostgreSQL advisory lock on
    a dedicated connection and holds it for as long as it runs. A second
    worker (another container, or WORKER_IN_API next to the container) waits
    as a standby and takes over if the first one stops. If the lock
    connection drops, the worker stops its jobs and goes back to waiting.

Run history and retries
    Every job run that did something or failed is saved in `job_runs`. A
    failed job is retried up to JOB_MAX_ATTEMPTS times, waiting
    JOB_RETRY_BASE_SECONDS, then three times as long each time.

Heartbeat
    The active worker updates `worker_heartbeats` every tick, which is how the
    API and the dashboard know whether it is running.
"""

import asyncio
import logging
import socket
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime, timedelta

from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.interval import IntervalTrigger
from sqlalchemy import text
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncConnection

from app import __version__
from app.core.config import Settings
from app.db.session import Database
from app.llm.base import ModelProvider
from app.llm.capabilities import CapabilityCache
from app.models import JobRun, WorkerHeartbeat
from app.models.enums import JobStatus
from app.worker.jobs import Jobs, error_text, retry_delay

logger = logging.getLogger("app.worker")

# Arbitrary, fixed key for pg_advisory_lock: "opsys-worker".
LOCK_KEY = 0x6F70_7379_7300
HEARTBEAT_NAME = "main"


def utcnow() -> datetime:
    return datetime.now(UTC)


def job_intervals(settings: Settings) -> list[tuple[str, timedelta]]:
    tick = timedelta(seconds=settings.worker_tick_seconds)
    out = [
        ("reminders", tick),
        ("automations", tick),
        ("integrations", tick),
        ("agent-runs", tick),
        ("housekeeping", timedelta(hours=6)),
    ]
    if settings.followup_interval_minutes > 0:
        out.append(("follow-ups", timedelta(minutes=settings.followup_interval_minutes)))
    if settings.indexer_interval_minutes > 0:
        out.append(("search-index", timedelta(minutes=settings.indexer_interval_minutes)))
    return out


class Worker:
    def __init__(
        self,
        settings: Settings,
        db: Database,
        provider: ModelProvider,
        capabilities: CapabilityCache | None = None,
        *,
        clock: Callable[[], datetime] = utcnow,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    ):
        self.settings = settings
        self.db = db
        self.clock = clock
        self.sleep = sleep
        self.jobs = Jobs(settings, db, provider, capabilities or CapabilityCache(), clock)
        self.host = socket.gethostname()[:200]
        self.started_at = clock()
        self.active = False
        self._stop = asyncio.Event()
        self._task: asyncio.Task | None = None
        self._lock_conn: AsyncConnection | None = None
        self._scheduler: AsyncIOScheduler | None = None

    # --- job table ----------------------------------------------------------------

    def schedule(self) -> list[tuple[str, Callable[[], Awaitable[str | None]], timedelta]]:
        """(name, job, interval) for every job this worker runs."""
        jobs = {
            "reminders": self.jobs.reminders,
            "automations": self.jobs.automations,
            "integrations": self.jobs.integrations,
            "agent-runs": self.jobs.agent_runs,
            "housekeeping": self.jobs.housekeeping,
            "search-index": self.jobs.index,
            "follow-ups": self.jobs.follow_ups,
        }
        return [(name, jobs[name], every) for name, every in job_intervals(self.settings)]

    # --- running a job with history and retries ---------------------------------

    async def run_job(self, name: str, job: Callable[[], Awaitable[str | None]]) -> None:
        attempts = self.settings.job_max_attempts
        for attempt in range(1, attempts + 1):
            started = self.clock()
            try:
                summary = await job()
            except Exception as exc:  # noqa: BLE001 - recorded and retried
                final = attempt >= attempts
                error = error_text(exc)
                logger.warning("Job %s failed (attempt %s/%s): %s", name, attempt, attempts, error)
                await self._record(
                    name,
                    started,
                    JobStatus.failed if final else JobStatus.retrying,
                    attempt,
                    error=error,
                )
                if final or self._stop.is_set():
                    return
                await self.sleep(retry_delay(self.settings, attempt).total_seconds())
                continue
            if summary or attempt > 1:
                await self._record(name, started, JobStatus.succeeded, attempt, summary=summary)
                logger.info("Job %s: %s", name, summary or "succeeded")
            return

    async def _record(
        self,
        name: str,
        started: datetime,
        status: JobStatus,
        attempt: int,
        *,
        summary: str | None = None,
        error: str | None = None,
    ) -> None:
        try:
            async with self.db.sessionmaker() as session:
                session.add(
                    JobRun(
                        job=name,
                        started_at=started,
                        finished_at=self.clock(),
                        status=status,
                        attempt=attempt,
                        summary=summary,
                        error=error[:2000] if error else None,
                    )
                )
                await session.commit()
        except Exception:  # noqa: BLE001 - the database may be the problem
            logger.exception("Could not record a run of job %s", name)

    # --- heartbeat --------------------------------------------------------------------

    async def heartbeat(self) -> None:
        now = self.clock()
        values = dict(
            name=HEARTBEAT_NAME,
            host=self.host,
            version=__version__,
            started_at=self.started_at,
            last_seen_at=now,
        )
        stmt = insert(WorkerHeartbeat).values(**values)
        stmt = stmt.on_conflict_do_update(
            index_elements=["name"],
            set_={k: v for k, v in values.items() if k != "name"},
        )
        async with self.db.sessionmaker() as session:
            await session.execute(stmt)
            await session.commit()

    # --- leadership -------------------------------------------------------------------

    async def try_acquire(self) -> bool:
        if self._lock_conn is not None:
            return True
        conn = await self.db.engine.connect()
        try:
            got = (
                await conn.execute(text("SELECT pg_try_advisory_lock(:k)"), {"k": LOCK_KEY})
            ).scalar_one()
            # Commit so the connection is not left "idle in transaction";
            # session-level advisory locks survive commits.
            await conn.commit()
        except Exception:
            await conn.close()
            raise
        if not got:
            await conn.close()
            return False
        self._lock_conn = conn
        return True

    async def lock_alive(self) -> bool:
        if self._lock_conn is None:
            return False
        try:
            await self._lock_conn.execute(text("SELECT 1"))
            await self._lock_conn.commit()
            return True
        except Exception:  # noqa: BLE001
            return False

    async def release(self) -> None:
        conn, self._lock_conn = self._lock_conn, None
        if conn is None:
            return
        try:
            await conn.execute(text("SELECT pg_advisory_unlock(:k)"), {"k": LOCK_KEY})
            await conn.commit()
        except Exception:  # noqa: BLE001 - closing the connection releases it anyway
            pass
        finally:
            try:
                await conn.close()
            except Exception:  # noqa: BLE001
                pass

    # --- lifecycle --------------------------------------------------------------------

    def _start_scheduler(self) -> None:
        # APScheduler logs every job execution at INFO; our own log lines
        # say when a job did something, so keep its chatter to warnings.
        logging.getLogger("apscheduler").setLevel(logging.WARNING)
        scheduler = AsyncIOScheduler(timezone=UTC)
        now = self.clock()
        for i, (name, job, every) in enumerate(self.schedule()):
            scheduler.add_job(
                self.run_job,
                IntervalTrigger(seconds=every.total_seconds(), timezone=UTC),
                args=[name, job],
                id=name,
                name=name,
                max_instances=1,
                coalesce=True,
                misfire_grace_time=int(every.total_seconds()),
                # Stagger the first runs a little so they do not all start at once.
                next_run_time=now + timedelta(seconds=1 + i),
            )
        scheduler.start()
        self._scheduler = scheduler

    def _stop_scheduler(self) -> None:
        if self._scheduler is not None:
            self._scheduler.shutdown(wait=False)
            self._scheduler = None

    async def run(self) -> None:
        """Run until stop() is called: wait for the lock, then run the jobs."""
        tick = self.settings.worker_tick_seconds
        waiting_logged = False
        while not self._stop.is_set():
            try:
                acquired = await self.try_acquire()
            except Exception as exc:  # noqa: BLE001 - database down: keep trying
                logger.warning("Worker cannot reach the database: %s", error_text(exc))
                acquired = False
            if not acquired:
                if not waiting_logged:
                    logger.info("Another worker is active; waiting as a standby")
                    waiting_logged = True
                await self._wait(tick)
                continue
            waiting_logged = False
            self.active = True
            logger.info(
                "Worker active on %s: %s",
                self.host,
                ", ".join(f"{n} every {int(e.total_seconds())}s" for n, _, e in self.schedule()),
            )
            self._start_scheduler()
            try:
                while not self._stop.is_set():
                    if not await self.lock_alive():
                        logger.warning("Lost the worker lock (database connection dropped)")
                        break
                    try:
                        await self.heartbeat()
                    except Exception as exc:  # noqa: BLE001
                        logger.warning("Heartbeat failed: %s", error_text(exc))
                    await self._wait(tick)
            finally:
                self._stop_scheduler()
                self.active = False
                await self.release()
        logger.info("Worker stopped")

    async def _wait(self, seconds: float) -> None:
        try:
            await asyncio.wait_for(self._stop.wait(), timeout=seconds)
        except TimeoutError:
            pass

    def start(self) -> asyncio.Task:
        """Run in the background of the current event loop (WORKER_IN_API)."""
        self._task = asyncio.create_task(self.run(), name="opsys-worker")
        return self._task

    async def stop(self) -> None:
        self._stop.set()
        if self._task is not None:
            await self._task
            self._task = None
