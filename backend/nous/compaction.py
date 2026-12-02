"""Folding older messages into a summary when a chat outgrows its context (compaction).

The summary is written by the chat's own provider and model, at the same context size (a
different ``num_ctx`` would make Ollama reload the model), without tools and without a reasoning
trace. It never fails a turn: every failure becomes ``CompactionFailed`` and the caller falls
back to leaving the oldest messages out.
"""

from __future__ import annotations

import json
from typing import Any

import anyio

from backend.nous.base import ChatMessage, GenerationOptions, Provider, ProviderError
from backend.nous.context import CHARS_PER_TOKEN, estimate_text, shrink_tool_result

IDLE_TIMEOUT_S = 90.0  # no output for this long: give up
TOTAL_TIMEOUT_S = 240.0  # the whole summary (every chunk) takes longer: give up

SUMMARY_PROMPT = """You keep the working memory of a long conversation between the owner and The Logos, \
their assistant. Older messages are about to leave the assistant's view; your summary will replace them.

Write at most about 400 words, in exactly these sections:

Goal: the owner's original request, quoted word for word (up to 500 characters), then any later change to it.
Done so far: what The Logos has already done or answered.
Facts & decisions: names, numbers, dates, file paths, library ids, choices the owner made, and anything \
the owner asked to remember.
Open / next: what is unfinished and what comes next.

If a previous summary is given, carry everything still relevant forward from it. Use only what the \
conversation says: never invent, guess or add advice. Write plain text, no preamble."""


class CompactionFailed(Exception):
    """The summary could not be written; the caller falls back to leaving old messages out."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


def _line(message: dict[str, Any], limit: int) -> str:
    role = message["role"]
    text = message["content"].strip()
    if role == "tool":
        line = f"Tool {message.get('tool_name') or 'tool'} result:\n{shrink_tool_result(text)}"
    else:
        speaker = "Owner" if role == "user" else "The Logos"
        calls = " ".join(
            f"[called {c['name']} {json.dumps(c.get('arguments') or {})}]" for c in message.get("tool_calls") or []
        )
        line = f"{speaker}: {' '.join(part for part in (text, calls) if part)}"
    return line if len(line) <= limit else line[:limit] + " […]"


def transcript(previous: str | None, messages: list[dict[str, Any]], limit: int = 1_000_000) -> str:
    parts = [f"Previous summary:\n{previous.strip()}"] if previous else []
    parts += [_line(m, limit) for m in messages]
    return "\n\n".join(parts)


def _chunks(messages: list[dict[str, Any]], budget: int, line_limit: int) -> list[list[dict[str, Any]]]:
    """Consecutive groups whose transcripts (with room for a previous summary) stay under budget."""
    chunks: list[list[dict[str, Any]]] = []
    current: list[dict[str, Any]] = []
    for message in messages:
        if current and estimate_text(transcript("x" * line_limit, current + [message], line_limit)) > budget:
            chunks.append(current)
            current = []
        current.append(message)
    if current:
        chunks.append(current)
    return chunks


async def _one(provider: Provider, model: str, num_ctx: int | None, previous: str | None, messages: list[dict[str, Any]], line_limit: int) -> str:
    request = [ChatMessage("system", SUMMARY_PROMPT), ChatMessage("user", transcript(previous, messages, line_limit))]
    options = GenerationOptions(temperature=0.2, num_ctx=num_ctx, think=False)
    parts: list[str] = []
    stream = provider.stream_chat(model, request, options, tools=None)
    iterator = stream.__aiter__()
    try:
        while True:
            with anyio.fail_after(IDLE_TIMEOUT_S):
                try:
                    event = await iterator.__anext__()
                except StopAsyncIteration:
                    break
            if event.type == "content":
                parts.append(event.text)
    finally:
        with anyio.CancelScope(shield=True):
            await stream.aclose()
    text = "".join(parts).strip()
    if not text:
        raise CompactionFailed("the model wrote an empty summary")
    return text


_SAME = object()


async def summarise(
    provider: Provider,
    model: str,
    *,
    ctx: int,
    previous: str | None,
    messages: list[dict[str, Any]],
    num_ctx: Any = _SAME,
) -> str:
    """A summary of ``messages`` (and of the ``previous`` summary). Long input is summarised in
    chunks sized for ``ctx``, each chunk's summary carried into the next. ``num_ctx`` is what is
    sent to the provider (default: ``ctx``); pass the reply's own value — even None — so Ollama
    does not reload the model between the summary and the reply. Raises ``CompactionFailed``."""
    send = ctx if num_ctx is _SAME else num_ctx
    budget = max(ctx // 2 - estimate_text(SUMMARY_PROMPT), 256)
    line_limit = int(budget * CHARS_PER_TOKEN) // 2  # one message never takes more than half a chunk
    try:
        with anyio.fail_after(TOTAL_TIMEOUT_S):
            for chunk in _chunks(messages, budget, line_limit):
                previous = await _one(provider, model, send, previous, chunk, line_limit)
    except TimeoutError as exc:
        raise CompactionFailed("the summary took too long") from exc
    except ProviderError as exc:
        raise CompactionFailed(str(exc)) from exc
    if previous is None:
        raise CompactionFailed("nothing to summarise")
    return previous
