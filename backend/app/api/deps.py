"""FastAPI dependencies. Shared resources live on `app.state`, set in the lifespan."""

from fastapi import Request

from app.core.config import Settings
from app.db.session import Database
from app.llm.base import ModelProvider


def get_db(request: Request) -> Database:
    return request.app.state.db


def get_provider(request: Request) -> ModelProvider:
    return request.app.state.model_provider


def get_app_settings(request: Request) -> Settings:
    return request.app.state.settings
