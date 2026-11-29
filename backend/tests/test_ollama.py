import pytest

from app.llm.base import ModelNotFoundError, ProviderTimeoutError, ProviderUnavailableError
from app.llm.ollama import model_is_installed
from app.llm.service import get_runtime_status

from .conftest import FakeOllama, make_settings


def test_model_name_matching_treats_missing_tag_as_latest():
    assert model_is_installed("nomic-embed-text", ["nomic-embed-text:latest"])
    assert model_is_installed("llama3.2:3b", ["llama3.2:3b"])
    assert not model_is_installed("llama3.2", ["llama3.2:3b"])


async def test_health_reports_version(fake_ollama):
    health = await fake_ollama.provider().health()
    assert health.reachable and health.version == "0.12.0"


async def test_health_never_raises_when_down():
    health = await FakeOllama(down=True).provider().health()
    assert health.reachable is False
    assert "Cannot reach Ollama" in health.error


async def test_errors_are_typed():
    with pytest.raises(ProviderUnavailableError):
        await FakeOllama(down=True).provider().list_models()
    with pytest.raises(ProviderTimeoutError):
        await FakeOllama(timeout=True).provider().list_models()
    with pytest.raises(ModelNotFoundError):
        await FakeOllama(models=[]).provider().get_capabilities("missing:1b")


async def test_capabilities_parsed(fake_ollama):
    caps = await fake_ollama.provider().get_capabilities("llama3.2:3b")
    assert caps.tools is True and caps.embedding is False and caps.context_length == 8192


async def test_runtime_status_all_ready(fake_ollama):
    status = await get_runtime_status(fake_ollama.provider(), make_settings())
    roles = {r.role.value: r for r in status.roles}
    assert status.status == "ok"
    assert roles["chat"].status == "ready"
    assert roles["embedding"].status == "ready"
    assert roles["extraction"].status == "not_configured"


async def test_runtime_status_degraded_when_model_missing():
    ollama = FakeOllama(models=["llama3.2:3b"])
    status = await get_runtime_status(ollama.provider(), make_settings())
    roles = {r.role.value: r for r in status.roles}
    assert status.status == "degraded"
    assert roles["embedding"].status == "not_installed"
    assert "ollama pull nomic-embed-text" in roles["embedding"].warning


async def test_runtime_status_degraded_when_nothing_configured():
    settings = make_settings(model_chat=None, model_embedding=None)
    status = await get_runtime_status(FakeOllama(models=["x:1"]).provider(), settings)
    assert status.status == "degraded"


async def test_runtime_status_unavailable_when_down():
    ollama = FakeOllama(down=True)
    status = await get_runtime_status(ollama.provider(), make_settings())
    assert status.status == "unavailable"
    assert {r.status for r in status.roles} <= {"unknown", "not_configured"}


async def test_status_check_never_pulls_models(fake_ollama):
    await get_runtime_status(fake_ollama.provider(), make_settings(model_chat="absent:7b"))
    assert not any("/api/pull" in r for r in fake_ollama.requests)


async def test_embedding_role_warns_on_non_embedding_model():
    ollama = FakeOllama(models=["llama3.2:3b"], capabilities={"llama3.2:3b": ["completion"]})
    settings = make_settings(model_embedding="llama3.2:3b")
    status = await get_runtime_status(ollama.provider(), settings)
    emb = next(r for r in status.roles if r.role.value == "embedding")
    assert emb.status == "ready" and "embedding" in emb.warning
