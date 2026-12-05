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

    # --- Automation (Phase 6) --------------------------------------------
    # Who must approve assistant writes before they happen:
    #   unattended  only runs nobody is watching (scheduled automations)
    #   always      every write, in chat too
    #   never       nothing waits; every write runs and is audited
    assistant_approval: Literal["unattended", "always", "never"] = "unattended"
    # The background worker normally runs as its own container (`worker` in
    # docker-compose). True runs it inside the API process instead, which is
    # handy for `uvicorn --reload` development. A database lock makes sure only
    # one worker is active, so turning this on next to the container is safe.
    worker_in_api: bool = False
    # How often reminders and automations are checked.
    worker_tick_seconds: int = Field(default=30, ge=5, le=3600)
    # Background search indexing; 0 turns it off (search still indexes on the way).
    indexer_interval_minutes: int = Field(default=5, ge=0, le=1440)
    indexer_max_records: int = Field(default=500, ge=1, le=100_000)
    # A failed job is retried this many times in total, waiting
    # job_retry_base_seconds, then 3x, 9x... between attempts.
    job_max_attempts: int = Field(default=3, ge=1, le=10)
    job_retry_base_seconds: float = Field(default=30, ge=0, le=3600)
    # The job run history is pruned after this many days.
    job_history_days: int = Field(default=30, ge=1, le=3650)

    # Automatic reminders for tasks with a due time and for events.
    reminders_auto: bool = True
    reminder_task_minutes_before: int = Field(default=60, ge=0, le=10_080)
    reminder_event_minutes_before: int = Field(default=15, ge=0, le=10_080)
    # Tasks due on a date (no time) and all-day events are reminded at this
    # local time on the day instead.
    reminder_all_day_time: str = "08:00"
    # How far ahead automatic reminders are planned.
    reminder_lookahead_hours: int = Field(default=48, ge=1, le=24 * 31)

    # --- Integrations (Phase 7) -------------------------------------------
    # Passwords and tokens of integrations are encrypted with this key before
    # they are stored. Any long random string; changing it makes stored
    # credentials unreadable (connections must then be set up again).
    integration_secret_key: str | None = None
    # How often connected integrations are synced (minutes).
    integration_sync_minutes: int = Field(default=15, ge=1, le=24 * 60)
    integration_timeout_seconds: float = Field(default=30, gt=0, le=600)

    # Google (Calendar and Gmail, read-only). Create an OAuth client of type
    # "Web application" in Google Cloud and add the redirect URI below to it.
    google_client_id: str | None = None
    google_client_secret: str | None = None
    # Where Google sends the browser back after sign-in: the web UI's callback
    # page. If the browser cannot reach it (e.g. a headless server), the page
    # Google redirects to can be pasted into the app instead.
    google_redirect_uri: str = "http://localhost:3000/integrations/google/callback"
    # First calendar sync: events that ended up to this many days ago.
    google_calendar_past_days: int = Field(default=90, ge=0, le=3650)
    # First Gmail sync: emails from the last N days are matched to people.
    google_gmail_import_days: int = Field(default=14, ge=0, le=365)
    google_gmail_max_messages: int = Field(default=200, ge=1, le=2000)

    # MCP servers started as a local command (stdio) run inside the backend
    # container with its permissions. Off by default; HTTP servers always work.
    mcp_allow_stdio: bool = False
    # Characters of an MCP tool result passed back to the model.
    mcp_max_result_chars: int = Field(default=8000, ge=500, le=200_000)

    # --- Intelligence (Phase 8) ---------------------------------------------
    # How often the worker looks for follow-ups (minutes); 0 turns it off.
    followup_interval_minutes: int = Field(default=30, ge=0, le=24 * 60)
    # Emails older than this are not looked at for follow-ups.
    followup_lookback_days: int = Field(default=14, ge=1, le=365)
    # Suggest following up when someone has not answered your email for N days...
    followup_awaiting_reply_days: int = Field(default=3, ge=1, le=60)
    # ...and replying when you have not answered theirs for N days.
    followup_reply_needed_days: int = Field(default=1, ge=0, le=60)
    # Suggest noting next steps after meetings with people.
    followup_meetings: bool = True
    # Let the local model look for promises in imported emails (only the
    # email preview text, sent to MODEL_EXTRACTION, or MODEL_CHAT if unset).
    followup_extract_commitments: bool = True
    followup_extract_batch: int = Field(default=20, ge=1, le=500)
    # Add a short written summary by the chat model to the daily briefing.
    briefing_summary: bool = True

    @field_validator(
        "model_chat",
        "model_extraction",
        "model_embedding",
        "integration_secret_key",
        "google_client_id",
        "google_client_secret",
        mode="before",
    )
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

    @field_validator("reminder_all_day_time")
    @classmethod
    def _valid_time_of_day(cls, value: str) -> str:
        from datetime import time

        try:
            return time.fromisoformat(value.strip()).strftime("%H:%M")
        except ValueError as exc:
            raise ValueError(f"Expected a time like 08:00, got {value!r}") from exc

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
