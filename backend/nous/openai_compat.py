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
    ToolCall,
    ToolSpec,
    extract_error_message,
    is_local_url,
    map_transport_error,
    new_tool_call_id,
    parse_tool_arguments,
)


def _wire_message(message: ChatMessage) -> dict:
    """OpenAI chat-completions message format, including tool calls and tool results."""
    wire: dict = {"role": message.role, "content": message.content}
    if message.images:
        wire["content"] = [{"type": "text", "text": message.content}] + [
            {"type": "image_url", "image_url": {"url": f"data:image/png;base64,{image}"}} for image in message.images
        ]
    if message.tool_calls:
        wire["tool_calls"] = [
            {
                "id": call.id,
                "type": "function",
                "function": {"name": call.name, "arguments": json.dumps(call.arguments)},
            }
            for call in message.tool_calls
        ]
    if message.role == "tool":
        if not message.tool_call_id:
            raise ProviderError(
                "Tool results sent to an OpenAI-compatible provider need a tool_call_id", status_code=400
            )
        wire["tool_call_id"] = message.tool_call_id
    return wire


class _ToolCallAssembler:
    """Rebuilds tool calls that arrive as fragments across stream chunks."""

    def __init__(self, label: str) -> None:
        self.label = label
        self._parts: dict[int, dict[str, str]] = {}

    def add(self, fragment: dict) -> None:
        part = self._parts.setdefault(int(fragment.get("index", 0)), {"id": "", "name": "", "arguments": ""})
        if fragment.get("id"):
            part["id"] = fragment["id"]
        function = fragment.get("function") or {}
        part["name"] += function.get("name") or ""
        part["arguments"] += function.get("arguments") or ""

    def drain(self) -> list[ToolCall]:
        calls = []
        for index in sorted(self._parts):
            part = self._parts[index]
            if not part["name"]:
                raise InvalidUpstreamResponse(f"{self.label} returned a tool call without a name")
            arguments = parse_tool_arguments(part["arguments"], self.label)
            calls.append(ToolCall(part["id"] or new_tool_call_id(), part["name"], arguments))
        self._parts.clear()
        return calls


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

    async def capabilities(self, model: str) -> set[str]:
        return set()  # the OpenAI protocol does not say; images are not sent unless known

    def _client(self, read_timeout: float) -> httpx.AsyncClient:
        headers = {"Authorization": f"Bearer {self._api_key}"} if self._api_key else {}
        return httpx.AsyncClient(
            base_url=self.base_url + "/",
            headers=headers,
            transport=self._transport,
            timeout=httpx.Timeout(read_timeout, connect=5.0),
            verify=not self.base_url.startswith("http://"),  # as in ollama.py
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
        self,
        model: str,
        messages: list[ChatMessage],
        options: GenerationOptions,
        tools: list[ToolSpec] | None = None,
    ) -> AsyncIterator[StreamEvent]:
        payload: dict = {"model": model, "messages": [_wire_message(m) for m in messages], "stream": True}
        if options.temperature is not None:
            payload["temperature"] = options.temperature
        if tools:
            payload["tools"] = [tool.as_dict() for tool in tools]
        pending = _ToolCallAssembler(self.label)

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
                            for call in pending.drain():
                                yield StreamEvent("tool_call", tool_call=call)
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
                            for fragment in delta.get("tool_calls") or []:
                                pending.add(fragment)
                            if choice.get("finish_reason"):
                                for call in pending.drain():
                                    yield StreamEvent("tool_call", tool_call=call)
        except httpx.HTTPError as exc:
            raise map_transport_error(exc, self.label, self.base_url) from exc

        raise InvalidUpstreamResponse(f"{self.label} stream ended before completion")
