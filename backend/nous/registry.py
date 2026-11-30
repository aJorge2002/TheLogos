"""Registry of configured providers."""

from __future__ import annotations

from backend.nous.base import Provider, ProviderError


class UnknownProvider(ProviderError):
    status_code = 400
    code = "unknown_provider"


class ProviderRegistry:
    def __init__(self, providers: list[Provider]) -> None:
        if not providers:
            raise ValueError("At least one provider must be configured")
        self._providers = {p.id: p for p in providers}

    @property
    def default_id(self) -> str:
        return next(iter(self._providers))

    def get(self, provider_id: str | None) -> Provider:
        key = provider_id or self.default_id
        try:
            return self._providers[key]
        except KeyError:
            raise UnknownProvider(f"Provider {key} is not configured") from None

    def all(self) -> list[Provider]:
        return list(self._providers.values())
