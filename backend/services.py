"""Shared application services: settings and model resolution."""

from __future__ import annotations

import logging
import time

from pydantic import ValidationError

from backend.mnemosyne import Mnemosyne
from backend.nous import ModelNotFound, Provider, ProviderRegistry
from backend.schemas import AppSettings

log = logging.getLogger("logos")


def load_settings(store: Mnemosyne) -> AppSettings:
    stored = store.get_settings()
    try:
        return AppSettings.model_validate(stored)
    except ValidationError:
        log.warning("Stored settings are invalid; falling back to defaults per field")
        valid = {}
        for key, value in stored.items():
            try:
                AppSettings.model_validate({key: value})
                valid[key] = value
            except ValidationError:
                pass
        return AppSettings.model_validate(valid)


MODEL_LIST_S = 60.0  # how long a provider's list of models is trusted when choosing one for a message


async def _model_names(provider: Provider, wanted: str | None) -> list[str]:
    """The provider's models. Asking takes Ollama up to 0.6 s, so a recent list is good enough as long as
    it has the wanted model (one removed since is reported by the provider itself)."""
    listed = getattr(provider, "_listed_models", None)
    if listed is not None and wanted in listed[1] and time.monotonic() - listed[0] < MODEL_LIST_S:
        return listed[1]
    names = [m.name for m in await provider.list_models()]
    provider._listed_models = (time.monotonic(), names)  # type: ignore[attr-defined]
    return names


async def resolve_model(
    registry: ProviderRegistry,
    settings: AppSettings,
    provider_id: str | None,
    model: str | None,
) -> tuple[Provider, str]:
    """Pick the provider and model for a request, verifying the model exists.

    Raises ``ProviderError`` subclasses (unreachable provider, unknown model).
    """
    if provider_id is None:
        configured = {p.id for p in registry.all()}
        provider_id = settings.default_provider if settings.default_provider in configured else None
    provider = registry.get(provider_id)

    names = await _model_names(provider, model or settings.default_model)
    if not names:
        raise ModelNotFound(f"No models are available from {provider.label}")
    if model is None:
        use_default = settings.default_model in names and (
            settings.default_provider in (None, provider.id)
        )
        return provider, settings.default_model if use_default else names[0]  # type: ignore[return-value]
    if model not in names:
        raise ModelNotFound(f"Model {model} not available from {provider.label}")
    return provider, model
