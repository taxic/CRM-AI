"""FastAPI dependencies. Shared resources live on `app.state`, set in the lifespan."""

from collections.abc import AsyncIterator

from fastapi import Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.db.session import Database
from app.llm.base import ModelProvider


def get_db(request: Request) -> Database:
    return request.app.state.db


def get_provider(request: Request) -> ModelProvider:
    return request.app.state.model_provider


def get_app_settings(request: Request) -> Settings:
    return request.app.state.settings


async def get_session(request: Request) -> AsyncIterator[AsyncSession]:
    """A session per request. Route handlers commit explicitly after a write;
    anything not committed is rolled back when the session closes."""
    async with request.app.state.db.sessionmaker() as session:
        yield session
