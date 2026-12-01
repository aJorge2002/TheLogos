"""Ollama provider — the default, fully local intelligence backend."""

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
    ToolCall,
    ToolSpec,
    ToolsNotSupported,
    extract_error_message,
    is_local_url,
    map_transport_error,
    new_tool_call_id,
    parse_tool_arguments,
)

_STAT_KEYS = ("total_duration", "load_duration", "prompt_eval_count", "eval_count", "eval_duration")


def _wire_message(message: ChatMessage) -> dict:
    """Ollama's chat message format, including tool calls and tool results."""
    wire: dict = {"role": message.role, "content": message.content}
    if message.tool_calls:
        wire["tool_calls"] = [
            {"function": {"name": call.name, "arguments": call.arguments}} for call in message.tool_calls
        ]
    if message.role == "tool" and message.tool_name:
        wire["tool_name"] = message.tool_name
    if message.images:
        wire["images"] = list(message.images)
    return wire


class OllamaProvider:
    kind = "ollama"

    def __init__(
        self,
        base_url: str,
        *,
        timeout: float = 300.0,
        provider_id: str = "ollama",
        label: str = "Ollama",
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self.id = provider_id
        self.label = label
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout
        self._transport = transport
        self._capabilities: dict[str, set[str]] = {}

    @property
    def local(self) -> bool:
        return is_local_url(self.base_url)

    def _client(self, read_timeout: float) -> httpx.AsyncClient:
        return httpx.AsyncClient(
            base_url=self.base_url,
            transport=self._transport,
            timeout=httpx.Timeout(read_timeout, connect=5.0),
        )

    async def capabilities(self, model: str) -> set[str]:
        """Ask Ollama what a model supports (vision, tools, thinking…). Cached per model."""
        if model in self._capabilities:
            return self._capabilities[model]
        try:
            async with self._client(10.0) as client:
                response = await client.post("/api/show", json={"model": model})
            found = set(response.json().get("capabilities") or []) if response.status_code == 200 else set()
        except (httpx.HTTPError, ValueError):
            return set()  # unknown — not cached, so it is asked again next time
        self._capabilities[model] = found
        return found

    async def embed(self, model: str, texts: list[str]) -> list[list[float]]:
        """Embeddings for texts (one vector each), from a local embedding model."""
        try:
            async with self._client(120.0) as client:
                response = await client.post("/api/embed", json={"model": model, "input": texts, "truncate": True})
        except httpx.HTTPError as exc:
            raise map_transport_error(exc, self.label, self.base_url) from exc
        if response.status_code >= 400:
            raise ProviderError(f"{self.label} could not embed with {model}: {extract_error_message(response)}")
        vectors = response.json().get("embeddings")
        if not isinstance(vectors, list) or len(vectors) != len(texts):
            raise InvalidUpstreamResponse(f"Invalid embedding response from {self.label}")
        return vectors

    async def list_models(self) -> list[ModelInfo]:
        try:
            async with self._client(10.0) as client:
                response = await client.get("/api/tags")
        except httpx.HTTPError as exc:
            raise map_transport_error(exc, self.label, self.base_url) from exc

        if response.status_code >= 400:
            raise ProviderError(
                f"{self.label} returned HTTP {response.status_code}: {extract_error_message(response)}"
            )
        try:
            data = response.json()
        except ValueError as exc:
            raise InvalidUpstreamResponse(f"Invalid upstream response from {self.label}: {exc}") from exc
        if not isinstance(data, dict) or not isinstance(data.get("models"), list):
            raise InvalidUpstreamResponse(f"Invalid upstream response from {self.label}: missing 'models'")

        return [
            ModelInfo(
                name=item["name"],
                provider=self.id,
                details={k: item[k] for k in ("size", "modified_at", "details") if k in item},
            )
            for item in data["models"]
            if isinstance(item, dict) and isinstance(item.get("name"), str)
            and "embed" not in item["name"].lower()  # embedding models cannot chat
        ]

    def _tool_call(self, raw: dict) -> ToolCall:
        function = raw.get("function") if isinstance(raw, dict) else None
        name = function.get("name") if isinstance(function, dict) else None
        if not isinstance(name, str) or not name:
            raise InvalidUpstreamResponse(f"{self.label} returned a tool call without a name")
        arguments = parse_tool_arguments(function.get("arguments"), self.label)
        return ToolCall(raw.get("id") or new_tool_call_id(), name, arguments)

    async def stream_chat(
        self,
        model: str,
        messages: list[ChatMessage],
        options: GenerationOptions,
        tools: list[ToolSpec] | None = None,
    ) -> AsyncIterator[StreamEvent]:
        payload: dict = {"model": model, "messages": [_wire_message(m) for m in messages], "stream": True}
        if tools:
            payload["tools"] = [tool.as_dict() for tool in tools]
        model_options = {}
        if options.temperature is not None:
            model_options["temperature"] = options.temperature
        if options.num_ctx is not None:
            model_options["num_ctx"] = options.num_ctx
        if model_options:
            payload["options"] = model_options

        try:
            async with self._client(self.timeout) as client:
                async with client.stream("POST", "/api/chat", json=payload) as response:
                    if response.status_code >= 400:
                        await response.aread()
                        detail = extract_error_message(response)
                        if response.status_code == 404:
                            raise ModelNotFound(f"Model {model} not available: {detail}")
                        if "does not support tools" in detail:
                            raise ToolsNotSupported(f"Model {model} does not support tools: {detail}")
                        raise ProviderError(f"{self.label} error (HTTP {response.status_code}): {detail}")

                    async for line in response.aiter_lines():
                        if not line.strip():
                            continue
                        try:
                            chunk = json.loads(line)
                        except ValueError as exc:
                            raise InvalidUpstreamResponse(
                                f"Invalid upstream response from {self.label}: {exc}"
                            ) from exc
                        if chunk.get("error"):
                            raise ProviderError(f"{self.label} error: {chunk['error']}")
                        message = chunk.get("message") or {}
                        if message.get("thinking"):
                            yield StreamEvent("thinking", message["thinking"])
                        if message.get("content"):
                            yield StreamEvent("content", message["content"])
                        for raw_call in message.get("tool_calls") or []:
                            yield StreamEvent("tool_call", tool_call=self._tool_call(raw_call))
                        if chunk.get("done"):
                            stats = {k: chunk[k] for k in _STAT_KEYS if k in chunk}
                            yield StreamEvent("done", stats=stats)
                            return
        except httpx.HTTPError as exc:
            raise map_transport_error(exc, self.label, self.base_url) from exc

        raise InvalidUpstreamResponse(f"{self.label} stream ended before completion")
