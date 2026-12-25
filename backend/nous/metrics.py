"""What a reply cost, from measurements only.

Token counts and generation speed are the provider's own counters (Ollama reports them with the last
chunk); times are measured here with a monotonic clock. A number nobody reported is left out rather
than estimated, so the interface never shows a figure that was not measured.
"""

from __future__ import annotations

import time
from typing import Any, Callable

NS_PER_MS = 1_000_000
_OUTPUT = {"thinking", "content", "tool_call"}


class ReplyClock:
    """Times one model step, from the request to the last event."""

    def __init__(self, context_size: int | None = None, now: Callable[[], float] = time.monotonic) -> None:
        self._now = now
        self._started = now()
        self._first: float | None = None
        self.context_size = context_size

    def saw(self, event_type: str) -> None:
        if self._first is None and event_type in _OUTPUT:
            self._first = self._now()

    def elapsed(self) -> float:
        return self._now() - self._started

    def metrics(self, reported: dict[str, Any]) -> dict[str, Any]:
        found: dict[str, Any] = {"duration_ms": round((self._now() - self._started) * 1000)}
        if self._first is not None:
            found["first_token_ms"] = round((self._first - self._started) * 1000)
        if self.context_size:
            found["context_size"] = self.context_size
        prompt, written = _count(reported, "prompt_eval_count"), _count(reported, "eval_count")
        if prompt is not None:
            found["prompt_tokens"] = prompt
        if written is not None:
            found["completion_tokens"] = written
        writing_ns, load_ns = _count(reported, "eval_duration"), _count(reported, "load_duration")
        if written and writing_ns:
            found["tokens_per_second"] = round(written / (writing_ns / 1e9), 1)
        reading_ns = _count(reported, "prompt_eval_duration")
        if reading_ns is not None:
            found["read_ms"] = round(reading_ns / NS_PER_MS)
        if load_ns is not None:
            found["load_ms"] = round(load_ns / NS_PER_MS)
        return found


def _count(reported: dict[str, Any], key: str) -> int | None:
    value = reported.get(key)
    return value if isinstance(value, int) and not isinstance(value, bool) and value >= 0 else None
