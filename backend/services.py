"""Shared application services: settings and model resolution."""

from __future__ import annotations

import logging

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

    names = [m.name for m in await provider.list_models()]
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
