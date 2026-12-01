"""Entry point of the worker container: `python -m app.worker`.

Runs reminders, automations, background search indexing and housekeeping.
Stops cleanly on SIGTERM/SIGINT (docker compose stop, Ctrl-C).
"""

import asyncio
import contextlib
import logging
import signal

from app import __version__
from app.core.config import get_settings
from app.core.logging import configure_logging
from app.db.session import Database
from app.llm.service import build_provider
from app.worker.service import Worker

logger = logging.getLogger("app.worker")


async def main() -> None:
    settings = get_settings()
    configure_logging(settings.log_level, settings.log_format)
    db = Database(settings)
    provider = build_provider(settings)
    worker = Worker(settings, db, provider)
    logger.info(
        "Starting worker v%s (tick=%ss, approvals=%s)",
        __version__,
        settings.worker_tick_seconds,
        settings.assistant_approval,
    )
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGTERM, signal.SIGINT):
        with contextlib.suppress(NotImplementedError):  # not available on Windows
            loop.add_signal_handler(sig, lambda: asyncio.ensure_future(worker.stop()))
    task = worker.start()
    try:
        await task
    finally:
        await provider.aclose()
        await db.dispose()


if __name__ == "__main__":
    with contextlib.suppress(KeyboardInterrupt):
        asyncio.run(main())
