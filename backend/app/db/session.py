"""Database engine and session management (SQLAlchemy 2, async)."""

import logging
import time
from collections.abc import AsyncIterator

from sqlalchemy import text
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from app.core.config import Settings

logger = logging.getLogger(__name__)


class Database:
    def __init__(self, settings: Settings):
        self.engine: AsyncEngine = create_async_engine(
            settings.database_url,
            pool_pre_ping=True,
            connect_args={"timeout": settings.database_connect_timeout_seconds},
        )
        self.sessionmaker = async_sessionmaker(self.engine, expire_on_commit=False)

    async def session(self) -> AsyncIterator[AsyncSession]:
        async with self.sessionmaker() as session:
            yield session

    async def check(self) -> dict:
        """Run a trivial query. Never raises; returns a status dict."""
        started = time.perf_counter()
        try:
            async with self.engine.connect() as conn:
                version = (await conn.execute(text("SHOW server_version"))).scalar_one()
                revision = None
                has_alembic = (
                    await conn.execute(text("SELECT to_regclass('alembic_version') IS NOT NULL"))
                ).scalar_one()
                if has_alembic:
                    revision = (
                        await conn.execute(text("SELECT version_num FROM alembic_version"))
                    ).scalar_one_or_none()
            return {
                "status": "ok",
                "server_version": version,
                "migration_revision": revision,
                "latency_ms": round((time.perf_counter() - started) * 1000, 1),
            }
        except Exception as exc:  # noqa: BLE001 - health checks must not raise
            logger.warning("Database check failed: %s", exc.__class__.__name__)
            return {"status": "unavailable", "error": f"{exc.__class__.__name__}: {exc}"[:300]}

    async def dispose(self) -> None:
        await self.engine.dispose()
