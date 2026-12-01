"""System management: health, status, models and settings."""

from __future__ import annotations

import asyncio
import time
from typing import Any

from fastapi import APIRouter, Depends, Request

from backend import __version__
from backend.api.deps import get_registry, get_store
from backend.mnemosyne import Mnemosyne
from backend.nous import ModelInfo, Provider, ProviderError, ProviderRegistry
from backend.schemas import (
    AppSettings,
    HealthResponse,
    ModelOut,
    ModelsResponse,
    ProviderModelsError,
    SettingsUpdate,
)
from backend.services import load_settings

router = APIRouter(prefix="/api", tags=["system"])


@router.get("/health", response_model=HealthResponse)
async def health(request: Request) -> HealthResponse:
    """Backend liveness. Provider connectivity is reported by /api/status."""
    return HealthResponse(status="ok", version=__version__, started_at=request.app.state.started_wall)


async def _probe(provider: Provider) -> tuple[list[ModelInfo] | None, ProviderError | None]:
    try:
        return await provider.list_models(), None
    except ProviderError as exc:
        return None, exc


def _model_out(provider: Provider, model: ModelInfo) -> ModelOut:
    return ModelOut(
        id=f"{provider.id}/{model.name}",
        name=model.name,
        provider=provider.id,
        provider_label=provider.label,
        local=provider.local,
        details=model.details,
    )


@router.get("/models", response_model=ModelsResponse)
async def list_models(registry: ProviderRegistry = Depends(get_registry)) -> ModelsResponse:
    providers = registry.all()
    results = await asyncio.gather(*(_probe(p) for p in providers))
    models: list[ModelOut] = []
    errors: list[ProviderModelsError] = []
    for provider, (found, error) in zip(providers, results):
        if error is not None:
            errors.append(
                ProviderModelsError(provider=provider.id, detail=str(error), status=error.status_code)
            )
        else:
            models.extend(_model_out(provider, m) for m in found or [])
    if errors and len(errors) == len(providers):
        # Nothing reachable: surface the (first) upstream failure as the HTTP status.
        raise next(error for _, error in results if error is not None)
    return ModelsResponse(status="ok" if not errors else "partial", models=models, errors=errors)


@router.get("/status")
async def status(
    request: Request,
    registry: ProviderRegistry = Depends(get_registry),
    store: Mnemosyne = Depends(get_store),
) -> dict[str, Any]:
    settings = load_settings(store)
    providers = registry.all()
    results = await asyncio.gather(*(_probe(p) for p in providers))
    provider_status = []
    for provider, (found, error) in zip(providers, results):
        entry: dict[str, Any] = {
            "id": provider.id,
            "label": provider.label,
            "kind": provider.kind,
            "base_url": provider.base_url,
            "local": provider.local,
            "reachable": error is None,
            "model_count": len(found) if found is not None else 0,
            "detail": str(error) if error else None,
        }
        if hasattr(provider, "has_api_key"):
            entry["api_key_configured"] = provider.has_api_key
        provider_status.append(entry)

    try:
        storage: dict[str, Any] = {"status": "ok", **store.stats()}
    except Exception as exc:  # report, never crash the status page
        storage = {"status": "error", "detail": str(exc)}

    config = request.app.state.config
    healthy = storage["status"] == "ok" and all(p["reachable"] for p in provider_status)
    return {
        "status": "ok" if healthy else "degraded",
        "backend": {
            "status": "ok",
            "version": __version__,
            "uptime_seconds": round(time.monotonic() - request.app.state.started_at, 1),
            "host": config.host,
            "port": config.port,
        },
        "providers": provider_status,
        "default_provider": settings.default_provider or registry.default_id,
        "storage": storage,
        "images": request.app.state.images.status(),
        "settings": settings.model_dump(),
    }


@router.get("/settings", response_model=AppSettings)
async def get_settings(store: Mnemosyne = Depends(get_store)) -> AppSettings:
    return load_settings(store)


@router.patch("/settings", response_model=AppSettings)
async def update_settings(
    update: SettingsUpdate,
    store: Mnemosyne = Depends(get_store),
    registry: ProviderRegistry = Depends(get_registry),
) -> AppSettings:
    changes = update.model_dump(exclude_unset=True)
    if changes.get("system_prompt", "") is None:
        changes["system_prompt"] = AppSettings().system_prompt
    if changes.get("context_max_messages", 1) is None:
        changes["context_max_messages"] = AppSettings().context_max_messages
    if changes.get("default_provider") is not None:
        registry.get(changes["default_provider"])  # raises 400 if unknown
    merged = AppSettings.model_validate({**load_settings(store).model_dump(), **changes})
    store.save_settings(merged.model_dump())
    return merged
