"""Provider contract shared by every intelligence backend.

The API layer and the frontend only ever see these types, so a new provider can be
added without changing either.
"""

from __future__ import annotations

import json
import uuid
from dataclasses import dataclass, field
from typing import Any, AsyncIterator, Literal, Protocol, runtime_checkable
from urllib.parse import urlparse

import httpx

LOCAL_HOSTS = {"127.0.0.1", "localhost", "::1"}


@dataclass(frozen=True)
class ToolSpec:
    """A tool offered to the model: a name, a description and a JSON-schema object."""

    name: str
    description: str
    parameters: dict[str, Any]

    def as_dict(self) -> dict[str, Any]:
        # The function-tool wire format shared by Ollama and OpenAI-compatible APIs.
        return {
            "type": "function",
            "function": {"name": self.name, "description": self.description, "parameters": self.parameters},
        }


@dataclass(frozen=True)
class ToolCall:
    """A model's request to call a tool. Reporting a call never executes it."""

    id: str
    name: str
    arguments: dict[str, Any]

    def as_dict(self) -> dict[str, Any]:
        return {"id": self.id, "name": self.name, "arguments": self.arguments}


def new_tool_call_id() -> str:
    return f"call_{uuid.uuid4().hex[:12]}"


@dataclass(frozen=True)
class ChatMessage:
    """A provider-neutral chat message.

    ``assistant`` messages may carry ``tool_calls``; ``tool`` messages carry a tool result
    and identify the call by ``tool_name`` (Ollama) and/or ``tool_call_id`` (OpenAI).
    """

    role: str
    content: str
    tool_calls: tuple[ToolCall, ...] = ()
    tool_name: str | None = None
    tool_call_id: str | None = None
    images: tuple[str, ...] = ()  # base64-encoded images, for models that can see


@dataclass(frozen=True)
class ModelInfo:
    name: str
    provider: str
    details: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class GenerationOptions:
    temperature: float | None = None
    num_ctx: int | None = None
    think: bool | None = None  # None: the model's default; False: no reasoning trace


@dataclass(frozen=True)
class StreamEvent:
    type: Literal["content", "thinking", "tool_call", "done"]
    text: str = ""
    stats: dict[str, Any] | None = None
    tool_call: ToolCall | None = None


class ProviderError(Exception):
    """An upstream provider failed. ``status_code`` is the HTTP status to surface."""

    status_code = 502
    code = "provider_error"

    def __init__(self, message: str, status_code: int | None = None) -> None:
        super().__init__(message)
        if status_code is not None:
            self.status_code = status_code


class ProviderUnavailable(ProviderError):
    status_code = 503
    code = "provider_unavailable"


class ProviderTimeout(ProviderError):
    status_code = 504
    code = "provider_timeout"


class ModelNotFound(ProviderError):
    status_code = 400
    code = "model_unavailable"


class InvalidUpstreamResponse(ProviderError):
    status_code = 502
    code = "invalid_upstream_response"


class ToolsNotSupported(ProviderError):
    status_code = 400
    code = "tools_unsupported"


class ContextTooSmall(ProviderError):
    """The request cannot fit the context size the model runs at."""

    status_code = 413
    code = "context_too_small"


def parse_tool_arguments(raw: Any, label: str) -> dict[str, Any]:
    """Tool arguments arrive as an object (Ollama) or a JSON string (OpenAI)."""
    if raw is None or raw == "":
        return {}
    if isinstance(raw, str):
        try:
            raw = json.loads(raw)
        except ValueError as exc:
            raise InvalidUpstreamResponse(f"{label} returned a tool call with invalid arguments: {exc}") from exc
    if not isinstance(raw, dict):
        raise InvalidUpstreamResponse(f"{label} returned a tool call whose arguments are not an object")
    return raw


@runtime_checkable
class Provider(Protocol):
    id: str
    label: str
    kind: str
    base_url: str

    @property
    def local(self) -> bool: ...

    async def list_models(self) -> list[ModelInfo]: ...

    async def capabilities(self, model: str) -> set[str]:
        """What the model can do (e.g. "vision", "tools"); empty when unknown."""
        ...

    def stream_chat(
        self,
        model: str,
        messages: list[ChatMessage],
        options: GenerationOptions,
        tools: list[ToolSpec] | None = None,
    ) -> AsyncIterator[StreamEvent]: ...


def is_local_url(url: str) -> bool:
    return (urlparse(url).hostname or "") in LOCAL_HOSTS


def map_transport_error(exc: httpx.HTTPError, label: str, base_url: str) -> ProviderError:
    """Translate an httpx transport failure into a provider error."""
    if isinstance(exc, httpx.TimeoutException):
        return ProviderTimeout(f"{label} timed out at {base_url}: {exc}")
    if isinstance(exc, httpx.ConnectError):
        return ProviderUnavailable(f"Cannot reach {label} at {base_url}: {exc}")
    return ProviderUnavailable(f"{label} request failed: {exc}")


def extract_error_message(response: httpx.Response) -> str:
    """Best-effort human-readable error text from an upstream error body."""
    try:
        body = response.json()
    except ValueError:
        return response.text.strip()[:500] or response.reason_phrase
    if isinstance(body, dict):
        error = body.get("error")
        if isinstance(error, dict):
            return str(error.get("message") or error)
        if error:
            return str(error)
    return str(body)[:500]
