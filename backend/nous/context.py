"""Conversation context management: which stored messages are sent to the model."""

from __future__ import annotations

import json
import math
from typing import Any, Iterable

from backend.nous.base import ChatMessage, ToolCall, ToolSpec

# --- size estimates -------------------------------------------------------------------------
# Deliberately pessimistic (English averages ~4 characters a token): better to compact a little
# early than to let Ollama silently cut the front of the prompt.
CHARS_PER_TOKEN = 3.5
IMAGE_TOKENS = 768
MESSAGE_OVERHEAD = 4
TRIGGER = 0.75  # compact when the prompt passes this share of the budget…
TARGET = 0.5  # …down to this share, so the next step does not compact again
LOW_BUDGET = 1024  # below this the tools and memories crowd out the conversation


def estimate_text(text: str) -> int:
    return math.ceil(len(text) / CHARS_PER_TOKEN)


def estimate_messages(messages: Iterable[ChatMessage]) -> int:
    total = 0
    for message in messages:
        total += estimate_text(message.content) + MESSAGE_OVERHEAD + IMAGE_TOKENS * len(message.images)
        for call in message.tool_calls:
            total += estimate_text(call.name) + estimate_text(json.dumps(call.arguments))
    return total


def estimate_tools(specs: list[ToolSpec] | None) -> int:
    if not specs:
        return 0
    return estimate_text(json.dumps([spec.as_dict() for spec in specs]))


def prompt_budget(ctx: int, specs: list[ToolSpec] | None) -> int:
    """Tokens left for the prompt once the reply and the tool definitions have their room."""
    return ctx - min(ctx // 4, 2048) - estimate_tools(specs)

# Messages whose content is meaningful to the model. Failed or still-streaming
# replies are excluded; cancelled replies keep whatever was generated.
_USABLE_STATUSES = {"complete", "cancelled", "interrupted"}


def _usable(message: dict[str, Any]) -> bool:
    role = message["role"]
    if role == "tool":
        return True  # every tool call must keep its result, even a failed or denied one
    if role not in ("user", "assistant"):
        return False
    if message.get("status", "complete") not in _USABLE_STATUSES:
        return False
    return bool(message["content"].strip() or message.get("tool_calls"))


def _to_chat(message: dict[str, Any]) -> ChatMessage:
    calls = tuple(
        ToolCall(call["id"], call["name"], call.get("arguments") or {}) for call in message.get("tool_calls") or []
    )
    return ChatMessage(
        message["role"],
        message["content"],
        tool_calls=calls,
        tool_name=message.get("tool_name"),
        tool_call_id=message.get("tool_call_id"),
        images=tuple(message.get("images") or ()),
    )


def _answered_calls_only(messages: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Drop tool calls that never got a result (stopped mid-approval, crash): a call with no
    answer is rejected by OpenAI-compatible APIs and confuses models."""
    answered = {m.get("tool_call_id") for m in messages if m["role"] == "tool"}
    cleaned = []
    for message in messages:
        calls = message.get("tool_calls")
        if calls:
            kept = [call for call in calls if call.get("id") in answered]
            if len(kept) != len(calls):
                message = {**message, "tool_calls": kept or None}
                if not kept and not message["content"].strip():
                    continue
        cleaned.append(message)
    return cleaned


def build_context(
    history: Iterable[dict[str, Any]], *, system_prompt: str, max_messages: int
) -> list[ChatMessage]:
    usable = _answered_calls_only([m for m in history if _usable(m)])
    window = usable[-max_messages:] if max_messages > 0 else []
    # Never open the window in the middle of a tool exchange: a tool result without the
    # call that produced it is meaningless (and rejected by OpenAI-compatible APIs).
    while window and window[0]["role"] == "tool":
        window.pop(0)
    prompt = system_prompt.strip()
    return ([ChatMessage("system", prompt)] if prompt else []) + [_to_chat(m) for m in window]
