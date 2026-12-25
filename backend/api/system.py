"""System management: health, status, models and settings."""

from __future__ import annotations

import asyncio
import time
from typing import Any

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel

from backend import __version__, hardware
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
from backend.services import load_settings, resolve_model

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


@router.get("/runtime")
async def runtime(request: Request, registry: ProviderRegistry = Depends(get_registry)) -> dict[str, Any]:
    """What the computer is doing for The Logos right now, cheap enough to poll: models in memory,
    free memory, images being made, departments at work, and how many things wait for the owner."""
    state = request.app.state
    readers = [p.loaded_models() for p in registry.all() if hasattr(p, "loaded_models")]
    loaded = [m for found in await asyncio.gather(*readers) for m in found]
    loaded.sort(key=lambda m: m["size_bytes"] or 0, reverse=True)  # the chat model before the small embedding model
    images = state.images.status()
    company = state.company.status()
    return {
        "models": loaded,
        "memory": hardware.memory(),
        "machine": hardware.machine(),
        "images": {key: images.get(key) for key in ("installed", "loaded", "generating", "device")},
        "working": [
            {
                **{key: d["working_on"][key] for key in ("id", "department", "department_label", "kind_label", "prospect_id", "prospect_name", "progress", "started_at")},
                "stage": state.company.stage[d["key"]],  # reading | thinking | writing, while its model answers
            }
            for d in company["departments"]
            if d["working_on"]
        ],
        "attention": {
            "plans": sum(p["status"] in ("proposed", "waiting") for p in state.plans.list()),
            "follow_ups": len(state.prospects.list(due=True)),
            "drafts": company["drafts_waiting"],
            "orders": len([o for o in company["waiting_owner"] if o["department"] != "outreach"]),
        },
    }


class LoadRequest(BaseModel):
    provider: str
    model: str


@router.post("/models/load")
async def load_model(body: LoadRequest, request: Request, registry: ProviderRegistry = Depends(get_registry), store: Mnemosyne = Depends(get_store)) -> dict[str, str]:
    """Load the chat's model before the first message is sent. Does nothing when it is in memory already,
    or when the memory is needed for something else (departments at work, an image being made)."""
    state = request.app.state
    provider = registry.get(body.provider)
    load = getattr(provider, "load", None)
    if load is None or not provider.local or not state.config.preload:
        return {"status": "not_needed"}
    if state.images.status().get("generating") or any(state.company.current.values()) or state.plan_runner.current is not None or state.turns.active:
        return {"status": "busy"}
    settings = load_settings(store)
    _, model = await resolve_model(registry, settings, body.provider, body.model)
    if any(m["name"] == model for m in await provider.loaded_models()):
        return {"status": "loaded"}
    await load(model, settings.num_ctx)
    return {"status": "loaded"}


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
