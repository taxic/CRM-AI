import json
import os

import httpx
import pytest
from fastapi.testclient import TestClient

from app.core.config import Settings
from app.db.session import Database
from app.llm.ollama import OllamaProvider
from app.main import create_app

# Real Postgres for DB tests. Docker Compose / CI sets this; without it, the
# database-backed tests are skipped rather than failing.
TEST_DATABASE_URL = os.environ.get("TEST_DATABASE_URL")
UNREACHABLE_DB_URL = "postgresql+asyncpg://nobody:nothing@127.0.0.1:1/none"


def make_settings(**overrides) -> Settings:
    base = dict(
        environment="test",
        database_url=TEST_DATABASE_URL or UNREACHABLE_DB_URL,
        database_connect_timeout_seconds=2,
        ollama_base_url="http://ollama.test:11434",
        model_chat="llama3.2:3b",
        model_extraction=None,
        model_embedding="nomic-embed-text",
        _env_file=None,
    )
    base.update(overrides)
    return Settings(**base)


class FakeOllama:
    """In-memory stand-in for the Ollama HTTP API."""

    def __init__(self, models=None, capabilities=None, down=False, timeout=False):
        self.models = models if models is not None else []
        self.capabilities = capabilities or {}
        self.down = down
        self.timeout = timeout
        self.requests: list[str] = []

    def handler(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(f"{request.method} {request.url.path}")
        if self.down:
            raise httpx.ConnectError("connection refused", request=request)
        if self.timeout:
            raise httpx.ReadTimeout("timed out", request=request)
        path = request.url.path
        if path == "/api/version":
            return httpx.Response(200, json={"version": "0.12.0"})
        if path == "/api/tags":
            return httpx.Response(
                200,
                json={
                    "models": [
                        {"name": m, "size": 1000, "details": {"family": "test"}}
                        for m in self.models
                    ]
                },
            )
        if path == "/api/show":
            name = json.loads(request.content)["model"]
            normalized = name if ":" in name else f"{name}:latest"
            if normalized not in self.models and name not in self.models:
                return httpx.Response(404, json={"error": f"model '{name}' not found"})
            return httpx.Response(
                200,
                json={
                    "capabilities": self.capabilities.get(name, ["completion"]),
                    "model_info": {"test.context_length": 8192},
                },
            )
        return httpx.Response(404)

    def provider(self, base_url="http://ollama.test:11434") -> OllamaProvider:
        return OllamaProvider(base_url, transport=httpx.MockTransport(self.handler))


@pytest.fixture
def fake_ollama() -> FakeOllama:
    return FakeOllama(
        models=["llama3.2:3b", "nomic-embed-text:latest"],
        capabilities={"llama3.2:3b": ["completion", "tools"], "nomic-embed-text": ["embedding"]},
    )


@pytest.fixture
def make_client():
    clients = []

    def _make(settings: Settings | None = None, ollama: FakeOllama | None = None) -> TestClient:
        settings = settings or make_settings()
        ollama = ollama or FakeOllama(down=True)
        app = create_app(settings, db=Database(settings), model_provider=ollama.provider())
        client = TestClient(app)
        client.__enter__()
        clients.append(client)
        return client

    yield _make
    for c in clients:
        c.__exit__(None, None, None)


requires_db = pytest.mark.skipif(not TEST_DATABASE_URL, reason="TEST_DATABASE_URL not set")
