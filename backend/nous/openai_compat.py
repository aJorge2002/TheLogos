"""OpenAI-compatible provider (opt-in).

Covers hosted APIs and local servers that speak the OpenAI chat-completions protocol
(LM Studio, llama.cpp server, vLLM, ...). It is only registered when explicitly
configured through environment variables; see ``backend.config``.
"""

from __future__ import annotations

import json
from typing import AsyncIterator

import httpx

from backend.nous.base import (
    ChatMessage,
    GenerationOptions,
    InvalidUpstreamResponse,
    ModelInfo,
    ModelNotFound,
    ProviderError,
    StreamEvent,
    extract_error_message,
    is_local_url,
    map_transport_error,
)


class OpenAICompatibleProvider:
    kind = "openai_compatible"

    def __init__(
        self,
        base_url: str,
        *,
        api_key: str | None = None,
        provider_id: str = "openai",
        label: str = "OpenAI-compatible",
        timeout: float = 300.0,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self.id = provider_id
        self.label = label
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout
        self._api_key = api_key
        self._transport = transport

    @property
    def local(self) -> bool:
        return is_local_url(self.base_url)

    @property
    def has_api_key(self) -> bool:
        return bool(self._api_key)

    def _client(self, read_timeout: float) -> httpx.AsyncClient:
        headers = {"Authorization": f"Bearer {self._api_key}"} if self._api_key else {}
        return httpx.AsyncClient(
            base_url=self.base_url + "/",
            headers=headers,
            transport=self._transport,
            timeout=httpx.Timeout(read_timeout, connect=5.0),
        )

    def _raise_for_status(self, response: httpx.Response, model: str | None = None) -> None:
        if response.status_code < 400:
            return
        detail = extract_error_message(response)
        if response.status_code in (401, 403):
            raise ProviderError(f"{self.label} authentication failed: {detail}")
        if response.status_code == 404 and model:
            raise ModelNotFound(f"Model {model} not available: {detail}")
        raise ProviderError(f"{self.label} error (HTTP {response.status_code}): {detail}")

    async def list_models(self) -> list[ModelInfo]:
        try:
            async with self._client(15.0) as client:
                response = await client.get("models")
        except httpx.HTTPError as exc:
            raise map_transport_error(exc, self.label, self.base_url) from exc
        self._raise_for_status(response)
        try:
            data = response.json()["data"]
        except (ValueError, KeyError, TypeError) as exc:
            raise InvalidUpstreamResponse(f"Invalid upstream response from {self.label}: {exc}") from exc
        return [
            ModelInfo(name=item["id"], provider=self.id, details={})
            for item in data
            if isinstance(item, dict) and isinstance(item.get("id"), str)
        ]

    async def stream_chat(
        self, model: str, messages: list[ChatMessage], options: GenerationOptions
    ) -> AsyncIterator[StreamEvent]:
        payload: dict = {"model": model, "messages": [m.as_dict() for m in messages], "stream": True}
        if options.temperature is not None:
            payload["temperature"] = options.temperature

        try:
            async with self._client(self.timeout) as client:
                async with client.stream("POST", "chat/completions", json=payload) as response:
                    if response.status_code >= 400:
                        await response.aread()
                        self._raise_for_status(response, model)
                    async for line in response.aiter_lines():
                        line = line.strip()
                        if not line.startswith("data:"):
                            continue  # blank separators and SSE comments
                        data = line[len("data:"):].strip()
                        if data == "[DONE]":
                            yield StreamEvent("done", stats={})
                            return
                        try:
                            chunk = json.loads(data)
                        except ValueError as exc:
                            raise InvalidUpstreamResponse(
                                f"Invalid upstream response from {self.label}: {exc}"
                            ) from exc
                        if chunk.get("error"):
                            raise ProviderError(f"{self.label} error: {chunk['error']}")
                        for choice in chunk.get("choices") or []:
                            delta = choice.get("delta") or {}
                            if delta.get("reasoning_content"):
                                yield StreamEvent("thinking", delta["reasoning_content"])
                            if delta.get("content"):
                                yield StreamEvent("content", delta["content"])
        except httpx.HTTPError as exc:
            raise map_transport_error(exc, self.label, self.base_url) from exc

        raise InvalidUpstreamResponse(f"{self.label} stream ended before completion")
