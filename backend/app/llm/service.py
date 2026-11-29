"""Model status service: combines provider health with configured roles.

This is what the API exposes so a user can see, at a glance, whether Ollama
is up and whether each configured model is actually installed.
"""

from typing import Literal

from pydantic import BaseModel

from app.core.config import Settings
from app.llm.base import (
    ModelCapabilities,
    ModelInfo,
    ModelProvider,
    ModelProviderError,
    ModelRole,
    ProviderHealth,
)
from app.llm.ollama import OllamaProvider, model_is_installed


class RoleStatus(BaseModel):
    role: ModelRole
    model: str | None
    status: Literal["ready", "not_installed", "not_configured", "unknown"]
    capabilities: ModelCapabilities | None = None
    warning: str | None = None


class ModelRuntimeStatus(BaseModel):
    status: Literal["ok", "degraded", "unavailable"]
    provider: ProviderHealth
    cloud_models_enabled: bool
    installed_models: list[ModelInfo]
    roles: list[RoleStatus]


def build_provider(settings: Settings) -> ModelProvider:
    if settings.model_provider == "ollama":
        return OllamaProvider(
            settings.ollama_base_url,
            timeout_seconds=settings.ollama_timeout_seconds,
            health_timeout_seconds=settings.ollama_health_timeout_seconds,
            think=settings.ollama_think,
        )
    raise ValueError(f"Unsupported model provider: {settings.model_provider}")


async def get_runtime_status(provider: ModelProvider, settings: Settings) -> ModelRuntimeStatus:
    health = await provider.health()
    roles_cfg = settings.model_roles
    if not health.reachable:
        return ModelRuntimeStatus(
            status="unavailable",
            provider=health,
            cloud_models_enabled=settings.cloud_models_enabled,
            installed_models=[],
            roles=[
                RoleStatus(
                    role=ModelRole(role),
                    model=model,
                    status="unknown" if model else "not_configured",
                )
                for role, model in roles_cfg.items()
            ],
        )

    try:
        installed = await provider.list_models()
    except ModelProviderError as exc:
        health.error = str(exc)
        installed = []
    installed_names = [m.name for m in installed]

    roles: list[RoleStatus] = []
    for role, model in roles_cfg.items():
        if not model:
            roles.append(RoleStatus(role=ModelRole(role), model=None, status="not_configured"))
            continue
        if not model_is_installed(model, installed_names):
            roles.append(
                RoleStatus(
                    role=ModelRole(role),
                    model=model,
                    status="not_installed",
                    warning=f"Run: ollama pull {model}",
                )
            )
            continue
        caps: ModelCapabilities | None = None
        warning = None
        try:
            caps = await provider.get_capabilities(model)
        except ModelProviderError as exc:
            warning = f"Could not read capabilities: {exc}"
        if caps and role == ModelRole.EMBEDDING and caps.embedding is False:
            warning = "Model does not report embedding support"
        elif caps and role != ModelRole.EMBEDDING and caps.completion is False:
            warning = "Model does not report text completion support"
        roles.append(
            RoleStatus(
                role=ModelRole(role),
                model=model,
                status="ready",
                capabilities=caps,
                warning=warning,
            )
        )

    all_ready = all(r.status in ("ready", "not_configured") for r in roles) and not health.error
    any_configured = any(r.status != "not_configured" for r in roles)
    return ModelRuntimeStatus(
        status="ok" if all_ready and any_configured else "degraded",
        provider=health,
        cloud_models_enabled=settings.cloud_models_enabled,
        installed_models=installed,
        roles=roles,
    )
