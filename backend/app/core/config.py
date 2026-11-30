"""Application settings.

All configuration comes from environment variables (optionally a `.env` file).
Nothing else in the codebase should read `os.environ` directly.
"""

from functools import lru_cache
from typing import Literal

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    # --- General ---------------------------------------------------------
    app_name: str = "Personal Operations System"
    environment: Literal["development", "test", "production"] = "development"
    log_level: str = "INFO"
    log_format: Literal["text", "json"] = "text"
    # Comma-separated list of browser origins allowed to call the API.
    cors_origins: str = "http://localhost:3000"

    # --- Database --------------------------------------------------------
    database_url: str = "postgresql+asyncpg://opsys:opsys@localhost:5432/opsys"
    database_connect_timeout_seconds: float = 5.0

    # --- Model runtime ---------------------------------------------------
    # Ollama is the default (and, for now, only) provider. It runs as a
    # separate service; the backend only talks to it over HTTP.
    model_provider: Literal["ollama"] = "ollama"
    ollama_base_url: str = "http://localhost:11434"
    ollama_timeout_seconds: float = 120.0
    ollama_health_timeout_seconds: float = 5.0
    # Sent as Ollama's `think` option when set. Reasoning models (e.g. qwen3)
    # think by default, which is slow on CPU; `false` turns it off. Leave
    # unset for models without thinking support: Ollama may reject the option.
    ollama_think: bool | None = None

    # Models are assigned per workload ("role"). No defaults are baked into
    # the code: an unset role is reported as "not configured", never guessed.
    model_chat: str | None = None
    model_extraction: str | None = None
    model_embedding: str | None = None

    # Cloud providers are not implemented yet. This flag exists so that the
    # default is explicit and visible: personal data stays local.
    cloud_models_enabled: bool = Field(default=False)

    # --- Assistant (Phase 4 agent) ---------------------------------------
    # auto: pick the mode from live capability tests (recommended).
    # tools / json / chat_only: force a mode, e.g. to compare behaviour.
    assistant_mode: Literal["auto", "tools", "json", "chat_only"] = "auto"
    # Upper bound on model calls for one user message, so a confused model
    # cannot loop forever.
    assistant_max_steps: int = Field(default=6, ge=1, le=20)
    # Earlier messages of a conversation sent back to the model.
    assistant_history_messages: int = Field(default=20, ge=0, le=200)
    assistant_temperature: float = Field(default=0.2, ge=0, le=2)
    # Off: the assistant can read and answer, but has no create/update tools.
    assistant_allow_writes: bool = True
    # On: the assistant saves lasting facts and preferences it hears on its
    # own (each save is shown in its reply). Off: only when asked to remember.
    assistant_auto_memory: bool = True
    # Context added to every message: standing preferences/instructions, and
    # the records and memories that best match the message.
    assistant_context_memories: int = Field(default=20, ge=0, le=100)
    assistant_context_hits: int = Field(default=6, ge=0, le=30)

    # --- Memory and search (Phase 5) -------------------------------------
    # Records embedded before a search runs, so new records become findable
    # without a background job. The rest is picked up by later searches or
    # by POST /api/search/reindex.
    search_sync_limit: int = Field(default=64, ge=0, le=10_000)
    search_embed_batch: int = Field(default=32, ge=1, le=512)
    # Meaning matches below this cosine similarity are dropped. Depends on the
    # embedding model; lower it if relevant records are missed.
    search_min_similarity: float = Field(default=0.35, ge=-1, le=1)

    # Time zone used to interpret times like "Friday 5pm" when the caller does
    # not send one (the web UI sends the browser's).
    default_timezone: str = "UTC"

    @field_validator("model_chat", "model_extraction", "model_embedding", mode="before")
    @classmethod
    def _blank_to_none(cls, value: object) -> object:
        if isinstance(value, str) and not value.strip():
            return None
        return value.strip() if isinstance(value, str) else value

    @field_validator("default_timezone")
    @classmethod
    def _valid_timezone(cls, value: str) -> str:
        from zoneinfo import ZoneInfo

        try:
            ZoneInfo(value)
        except (KeyError, ValueError) as exc:
            raise ValueError(f"Unknown time zone: {value}") from exc
        return value

    @field_validator("ollama_base_url")
    @classmethod
    def _strip_trailing_slash(cls, value: str) -> str:
        return value.rstrip("/")

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]

    @property
    def model_roles(self) -> dict[str, str | None]:
        """Mapping of workload role -> configured model name (or None)."""
        return {
            "chat": self.model_chat,
            "extraction": self.model_extraction,
            "embedding": self.model_embedding,
        }


@lru_cache
def get_settings() -> Settings:
    return Settings()
