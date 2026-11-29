"""Provider-neutral types for the model layer.

Deliberately small: only what Phase 1 needs (availability and model
discovery) plus capability flags, so later phases do not assume every model
can do tool calling, structured output or embeddings.
"""

from abc import ABC, abstractmethod
from enum import StrEnum

from pydantic import BaseModel, Field


class ModelRole(StrEnum):
    CHAT = "chat"
    EXTRACTION = "extraction"
    EMBEDDING = "embedding"


class ModelProviderError(Exception):
    """Base error for model provider failures."""


class ProviderUnavailableError(ModelProviderError):
    """The provider could not be reached (connection refused, DNS, etc.)."""


class ProviderTimeoutError(ModelProviderError):
    """The provider did not answer in time."""


class ModelNotFoundError(ModelProviderError):
    """The requested model is not installed on the provider."""


class ModelInfo(BaseModel):
    name: str
    size_bytes: int | None = None
    family: str | None = None
    parameter_size: str | None = None
    quantization: str | None = None


class ModelCapabilities(BaseModel):
    """What a specific model reports it can do.

    `None` means unknown: callers must treat unknown as "not supported" until
    proven otherwise by a capability test (Phase 4).
    """

    completion: bool | None = None
    tools: bool | None = None
    embedding: bool | None = None
    vision: bool | None = None
    thinking: bool | None = None
    context_length: int | None = None
    raw: list[str] = Field(default_factory=list)


class ProviderHealth(BaseModel):
    provider: str
    base_url: str
    reachable: bool
    version: str | None = None
    latency_ms: float | None = None
    error: str | None = None


class ModelProvider(ABC):
    name: str

    @abstractmethod
    async def health(self) -> ProviderHealth:
        """Check reachability. Must not raise."""

    @abstractmethod
    async def list_models(self) -> list[ModelInfo]:
        """List installed models. Raises ModelProviderError subclasses."""

    @abstractmethod
    async def get_capabilities(self, model: str) -> ModelCapabilities:
        """Describe a model's capabilities. Raises ModelNotFoundError if absent."""

    async def aclose(self) -> None:  # pragma: no cover - optional hook
        return None
