"""Ollama provider: talks to a separately running Ollama over its HTTP API.

API reference: https://github.com/ollama/ollama/blob/main/docs/api.md
This module never pulls (downloads) models. Installation is explicit and
done by the user, e.g. `docker compose exec ollama ollama pull <model>`.
"""

import json
import logging
import re
import time
from typing import Any

import httpx

from app.llm.base import (
    CapabilityNotSupportedError,
    ChatMessage,
    ChatResult,
    ModelCapabilities,
    ModelInfo,
    ModelNotFoundError,
    ModelProvider,
    ModelProviderError,
    ProviderHealth,
    ProviderTimeoutError,
    ProviderUnavailableError,
    ToolCall,
    ToolSpec,
)

logger = logging.getLogger(__name__)

# Some reasoning models put their reasoning inline instead of in the
# separate `thinking` field. It is never shown as part of the answer.
_THINK_BLOCK = re.compile(r"<think>.*?</think>\s*", re.DOTALL)


class OllamaProvider(ModelProvider):
    name = "ollama"

    def __init__(
        self,
        base_url: str,
        *,
        timeout_seconds: float = 120.0,
        health_timeout_seconds: float = 5.0,
        think: bool | None = None,
        transport: httpx.AsyncBaseTransport | None = None,
    ):
        self.base_url = base_url.rstrip("/")
        self.health_timeout_seconds = health_timeout_seconds
        self.think = think
        self._client = httpx.AsyncClient(
            base_url=self.base_url, timeout=timeout_seconds, transport=transport
        )

    async def _request(
        self,
        method: str,
        path: str,
        *,
        timeout: float | None = None,  # noqa: ASYNC109 - per-request httpx timeout
        **kwargs,
    ) -> httpx.Response:
        try:
            extra = {"timeout": timeout} if timeout is not None else {}
            response = await self._client.request(method, path, **extra, **kwargs)
        except httpx.TimeoutException as exc:
            raise ProviderTimeoutError(f"Ollama timed out on {path}") from exc
        except httpx.TransportError as exc:
            raise ProviderUnavailableError(
                f"Cannot reach Ollama at {self.base_url}: {exc.__class__.__name__}"
            ) from exc
        return response

    async def health(self) -> ProviderHealth:
        started = time.perf_counter()
        try:
            response = await self._request(
                "GET", "/api/version", timeout=self.health_timeout_seconds
            )
            response.raise_for_status()
            version = response.json().get("version")
            return ProviderHealth(
                provider=self.name,
                base_url=self.base_url,
                reachable=True,
                version=version,
                latency_ms=round((time.perf_counter() - started) * 1000, 1),
            )
        except (ModelProviderError, httpx.HTTPError, ValueError) as exc:
            logger.info("Ollama health check failed: %s", exc)
            return ProviderHealth(
                provider=self.name, base_url=self.base_url, reachable=False, error=str(exc)
            )

    async def list_models(self) -> list[ModelInfo]:
        response = await self._request("GET", "/api/tags", timeout=self.health_timeout_seconds)
        if response.is_error:
            raise ModelProviderError(f"Ollama /api/tags returned HTTP {response.status_code}")
        models = []
        for item in response.json().get("models", []):
            details = item.get("details") or {}
            models.append(
                ModelInfo(
                    name=item.get("name") or item.get("model"),
                    size_bytes=item.get("size"),
                    family=details.get("family"),
                    parameter_size=details.get("parameter_size"),
                    quantization=details.get("quantization_level"),
                )
            )
        return models

    async def get_capabilities(self, model: str) -> ModelCapabilities:
        response = await self._request(
            "POST", "/api/show", json={"model": model}, timeout=self.health_timeout_seconds
        )
        if response.status_code == 404:
            raise ModelNotFoundError(f"Model '{model}' is not installed in Ollama")
        if response.is_error:
            raise ModelProviderError(f"Ollama /api/show returned HTTP {response.status_code}")
        data = response.json()
        # Newer Ollama versions report capabilities explicitly. Older ones do
        # not; we then leave flags as None (unknown) rather than guessing.
        caps: list[str] | None = data.get("capabilities")
        context_length = None
        for key, value in (data.get("model_info") or {}).items():
            if key.endswith(".context_length") and isinstance(value, int):
                context_length = value
                break
        if caps is None:
            return ModelCapabilities(context_length=context_length)
        return ModelCapabilities(
            completion="completion" in caps,
            tools="tools" in caps,
            embedding="embedding" in caps,
            vision="vision" in caps,
            thinking="thinking" in caps,
            context_length=context_length,
            raw=caps,
        )

    async def chat(
        self,
        model: str,
        messages: list[ChatMessage],
        *,
        tools: list[ToolSpec] | None = None,
        response_schema: dict[str, Any] | None = None,
        temperature: float | None = None,
    ) -> ChatResult:
        body: dict[str, Any] = {
            "model": model,
            "messages": [_to_ollama_message(m) for m in messages],
            "stream": False,
        }
        if tools:
            body["tools"] = [
                {
                    "type": "function",
                    "function": {
                        "name": t.name,
                        "description": t.description,
                        "parameters": t.parameters,
                    },
                }
                for t in tools
            ]
        if response_schema is not None:
            body["format"] = response_schema
        if self.think is not None:
            body["think"] = self.think
        if temperature is not None:
            body["options"] = {"temperature": temperature}

        response = await self._request("POST", "/api/chat", json=body)
        if response.is_error:
            raise _chat_error(model, response)
        data = response.json()
        raw = data.get("message") or {}
        message = ChatMessage(
            role="assistant",
            content=_THINK_BLOCK.sub("", raw.get("content") or "").strip(),
            tool_calls=[_parse_tool_call(c) for c in raw.get("tool_calls") or []],
        )
        total_ns = data.get("total_duration")
        return ChatResult(
            message=message,
            model=data.get("model") or model,
            duration_ms=round(total_ns / 1e6, 1) if isinstance(total_ns, int) else None,
            prompt_tokens=data.get("prompt_eval_count"),
            completion_tokens=data.get("eval_count"),
        )

    async def embed(self, model: str, texts: list[str]) -> list[list[float]]:
        if not texts:
            return []
        response = await self._request("POST", "/api/embed", json={"model": model, "input": texts})
        if response.is_error:
            raise _chat_error(model, response, endpoint="/api/embed")
        vectors = response.json().get("embeddings")
        if not isinstance(vectors, list) or len(vectors) != len(texts):
            raise ModelProviderError("Ollama /api/embed returned an unexpected response")
        return vectors

    async def aclose(self) -> None:
        await self._client.aclose()


def _to_ollama_message(message: ChatMessage) -> dict[str, Any]:
    out: dict[str, Any] = {"role": message.role, "content": message.content}
    if message.tool_calls:
        out["tool_calls"] = [
            {"function": {"name": c.name, "arguments": c.arguments}} for c in message.tool_calls
        ]
    if message.tool_name:
        out["tool_name"] = message.tool_name
    return out


def _parse_tool_call(raw: dict[str, Any]) -> ToolCall:
    fn = raw.get("function") or {}
    args = fn.get("arguments") or {}
    if isinstance(args, str):
        # Some versions and models send the arguments as a JSON string.
        try:
            args = json.loads(args)
        except ValueError:
            args = {"_unparsed": args}
    if not isinstance(args, dict):
        args = {"_unparsed": args}
    return ToolCall(name=str(fn.get("name") or ""), arguments=args)


def _chat_error(
    model: str, response: httpx.Response, endpoint: str = "/api/chat"
) -> ModelProviderError:
    try:
        detail = str(response.json().get("error") or "")
    except ValueError:
        detail = response.text[:300]
    if response.status_code == 404:
        return ModelNotFoundError(f"Model '{model}' is not installed in Ollama")
    if "not support" in detail:
        return CapabilityNotSupportedError(detail)
    return ModelProviderError(
        f"Ollama {endpoint} returned HTTP {response.status_code}: {detail or 'no detail'}"
    )


def model_is_installed(configured: str, installed: list[str]) -> bool:
    """Match Ollama names, treating a missing tag as ':latest'."""
    want = configured if ":" in configured else f"{configured}:latest"
    return any(want == (name if ":" in name else f"{name}:latest") for name in installed)
