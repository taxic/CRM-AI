"""Ollama provider: talks to a separately running Ollama over its HTTP API.

API reference: https://github.com/ollama/ollama/blob/main/docs/api.md
This module never pulls (downloads) models. Installation is explicit and
done by the user, e.g. `docker compose exec ollama ollama pull <model>`.
"""

import logging
import time

import httpx

from app.llm.base import (
    ModelCapabilities,
    ModelInfo,
    ModelNotFoundError,
    ModelProvider,
    ModelProviderError,
    ProviderHealth,
    ProviderTimeoutError,
    ProviderUnavailableError,
)

logger = logging.getLogger(__name__)


class OllamaProvider(ModelProvider):
    name = "ollama"

    def __init__(
        self,
        base_url: str,
        *,
        timeout_seconds: float = 120.0,
        health_timeout_seconds: float = 5.0,
        transport: httpx.AsyncBaseTransport | None = None,
    ):
        self.base_url = base_url.rstrip("/")
        self.health_timeout_seconds = health_timeout_seconds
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

    async def aclose(self) -> None:
        await self._client.aclose()


def model_is_installed(configured: str, installed: list[str]) -> bool:
    """Match Ollama names, treating a missing tag as ':latest'."""
    want = configured if ":" in configured else f"{configured}:latest"
    return any(want == (name if ":" in name else f"{name}:latest") for name in installed)
