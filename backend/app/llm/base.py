"""Provider-neutral types for the model layer.

Deliberately small: availability, model discovery, capability flags and a
single non-streaming chat call. Tool definitions and structured-output
schemas are plain JSON Schema, so nothing here is tied to one provider, and
no caller may assume a model supports tools or structured output without
checking (see app/llm/capabilities.py).
"""

from abc import ABC, abstractmethod
from enum import StrEnum
from typing import Any, Literal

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


class CapabilityNotSupportedError(ModelProviderError):
    """The model rejected a feature it does not support (e.g. tools)."""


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


class ToolSpec(BaseModel):
    """A function the model may ask the application to run."""

    name: str
    description: str
    parameters: dict[str, Any] = Field(description="JSON Schema of the arguments object")


class ToolCall(BaseModel):
    name: str
    arguments: dict[str, Any] = Field(default_factory=dict)


class ChatMessage(BaseModel):
    role: Literal["system", "user", "assistant", "tool"]
    content: str = ""
    tool_calls: list[ToolCall] = Field(default_factory=list)
    # For role="tool": which tool produced this result.
    tool_name: str | None = None


class ChatResult(BaseModel):
    message: ChatMessage
    model: str
    duration_ms: float | None = None
    prompt_tokens: int | None = None
    completion_tokens: int | None = None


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

    @abstractmethod
    async def chat(
        self,
        model: str,
        messages: list[ChatMessage],
        *,
        tools: list[ToolSpec] | None = None,
        response_schema: dict[str, Any] | None = None,
        temperature: float | None = None,
    ) -> ChatResult:
        """One chat turn, not streamed.

        `tools` enables native tool calling; `response_schema` asks for JSON
        matching that schema. Raises CapabilityNotSupportedError when the
        model refuses a feature, and the other ModelProviderError subclasses
        for availability problems.
        """

    async def embed(self, model: str, texts: list[str]) -> list[list[float]]:
        """One vector per text, in order. Raises the usual ModelProviderError
        subclasses; CapabilityNotSupportedError if the model cannot embed."""
        raise CapabilityNotSupportedError(f"{self.name} does not support embeddings")

    async def aclose(self) -> None:  # pragma: no cover - optional hook
        return None
