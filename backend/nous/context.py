"""Conversation context management: which stored messages are sent to the model."""

from __future__ import annotations

from typing import Any, Iterable

from backend.nous.base import ChatMessage

# Messages whose content is meaningful to the model. Failed or still-streaming
# replies are excluded; cancelled replies keep whatever was generated.
_USABLE_STATUSES = {"complete", "cancelled", "interrupted"}


def build_context(
    history: Iterable[dict[str, Any]], *, system_prompt: str, max_messages: int
) -> list[ChatMessage]:
    usable = [
        ChatMessage(m["role"], m["content"])
        for m in history
        if m["role"] in ("user", "assistant")
        and m.get("status", "complete") in _USABLE_STATUSES
        and m["content"].strip()
    ]
    window = usable[-max_messages:] if max_messages > 0 else []
    prompt = system_prompt.strip()
    return ([ChatMessage("system", prompt)] if prompt else []) + window
