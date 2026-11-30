import asyncio
import hashlib
import json
import math
import os
import re
import subprocess
import sys
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

import app.models  # noqa: F401  (registers tables on Base.metadata)
from app.core.config import Settings
from app.db.base import Base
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


# Words that mean the same thing share a dimension, so the fake embedding model
# finds "teeth" when the text says "dentist": a meaning match with no shared word.
CONCEPTS = [
    {"dentist", "dental", "teeth", "tooth"},
    {"coffee", "espresso", "latte", "cafe"},
    {"morning", "mornings", "early", "breakfast"},
    {"meeting", "meetings", "call", "calls", "catch"},
    {"spanish", "spain", "madrid"},
    {"invoice", "invoices", "billing", "payment"},
]
EMBED_DIM = 64


def fake_embedding(text: str) -> list[float]:
    vector = [0.0] * EMBED_DIM
    for word in re.findall(r"\w+", text.lower()):
        for i, group in enumerate(CONCEPTS):
            if word in group:
                vector[i] += 3.0
                break
        else:
            if len(word) > 2:
                slot = int(hashlib.md5(word.encode()).hexdigest(), 16) % (EMBED_DIM - 8)
                vector[8 + slot] += 1.0
    norm = math.sqrt(sum(v * v for v in vector)) or 1.0
    return [v / norm for v in vector]


class FakeOllama:
    """In-memory stand-in for the Ollama HTTP API."""

    def __init__(self, models=None, capabilities=None, down=False, timeout=False, chat=None):
        self.models = models if models is not None else []
        self.capabilities = capabilities or {}
        self.down = down
        self.timeout = timeout
        self.requests: list[str] = []
        # Called with the JSON body of each /api/chat request; returns either
        # an httpx.Response or the "message" dict of a successful reply.
        self.chat = chat
        self.chat_bodies: list[dict] = []
        self.embedded: list[str] = []  # every text sent to /api/embed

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
        if path == "/api/embed":
            body = json.loads(request.content)
            name = body["model"]
            normalized = name if ":" in name else f"{name}:latest"
            if normalized not in self.models and name not in self.models:
                return httpx.Response(404, json={"error": f"model '{name}' not found"})
            inputs = body["input"] if isinstance(body["input"], list) else [body["input"]]
            self.embedded.extend(inputs)
            return httpx.Response(
                200, json={"model": name, "embeddings": [fake_embedding(t) for t in inputs]}
            )
        if path == "/api/chat" and self.chat is not None:
            body = json.loads(request.content)
            self.chat_bodies.append(body)
            result = self.chat(body)
            if isinstance(result, httpx.Response):
                return result
            return httpx.Response(
                200,
                json={
                    "model": body["model"],
                    "message": {"role": "assistant", "content": "", **result},
                    "done": True,
                    "total_duration": 5_000_000,
                    "prompt_eval_count": 10,
                    "eval_count": 5,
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


# --- Database-backed API tests --------------------------------------------

BACKEND_DIR = Path(__file__).resolve().parent.parent


def _database_name(url: str) -> str:
    return url.rsplit("/", 1)[-1].split("?", 1)[0]


@pytest.fixture(scope="session")
def migrated_db() -> str:
    """Bring the test database to the latest migration, once per test run."""
    if not TEST_DATABASE_URL:
        pytest.skip("TEST_DATABASE_URL not set")
    # Tests empty every table between runs: refuse anything that is not
    # clearly a throwaway database, so real data can never be wiped.
    if "test" not in _database_name(TEST_DATABASE_URL):
        pytest.exit(f"Refusing to run destructive tests on {_database_name(TEST_DATABASE_URL)!r}")
    run_alembic("upgrade", "head")
    return TEST_DATABASE_URL


def run_alembic(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, "-m", "alembic", *args],
        cwd=BACKEND_DIR,
        env={**os.environ, "DATABASE_URL": TEST_DATABASE_URL or ""},
        check=True,
        capture_output=True,
        text=True,
    )


async def _truncate_all(url: str) -> None:
    engine = create_async_engine(url)
    tables = ", ".join(t.name for t in Base.metadata.sorted_tables)
    async with engine.begin() as conn:
        await conn.execute(text(f"TRUNCATE {tables} CASCADE"))
    await engine.dispose()


@pytest.fixture
def api(make_client, migrated_db) -> TestClient:
    """A client on an empty, fully migrated database."""
    asyncio.run(_truncate_all(migrated_db))
    return make_client()
