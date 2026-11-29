from app.core.config import Settings


def test_defaults_are_local_and_have_no_hardcoded_models(monkeypatch):
    for var in ("MODEL_CHAT", "MODEL_EXTRACTION", "MODEL_EMBEDDING", "CLOUD_MODELS_ENABLED"):
        monkeypatch.delenv(var, raising=False)
    s = Settings(_env_file=None)
    assert s.model_provider == "ollama"
    assert s.cloud_models_enabled is False
    assert s.model_roles == {"chat": None, "extraction": None, "embedding": None}


def test_env_vars_configure_models(monkeypatch):
    monkeypatch.setenv("MODEL_CHAT", "qwen3:8b")
    monkeypatch.setenv("MODEL_EXTRACTION", "  ")
    monkeypatch.setenv("OLLAMA_BASE_URL", "http://ollama:11434/")
    monkeypatch.setenv("CORS_ORIGINS", "http://a, http://b")
    s = Settings(_env_file=None)
    assert s.model_chat == "qwen3:8b"
    assert s.model_extraction is None  # blank means unset
    assert s.ollama_base_url == "http://ollama:11434"
    assert s.cors_origin_list == ["http://a", "http://b"]
