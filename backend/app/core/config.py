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

    # Models are assigned per workload ("role"). No defaults are baked into
    # the code: an unset role is reported as "not configured", never guessed.
    model_chat: str | None = None
    model_extraction: str | None = None
    model_embedding: str | None = None

    # Cloud providers are not implemented yet. This flag exists so that the
    # default is explicit and visible: personal data stays local.
    cloud_models_enabled: bool = Field(default=False)

    @field_validator("model_chat", "model_extraction", "model_embedding", mode="before")
    @classmethod
    def _blank_to_none(cls, value: object) -> object:
        if isinstance(value, str) and not value.strip():
            return None
        return value.strip() if isinstance(value, str) else value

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
