"""Conversation context management: which stored messages are sent to the model."""

from __future__ import annotations

import json
import math
from dataclasses import dataclass
from typing import Any, Iterable, Literal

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


SUMMARY_PREFIX = "Summary of earlier conversation (messages before this point are not shown to you):"
EXCERPT_CHARS = 1200
# Room kept for the summary that will replace folded messages (~400 words).
SUMMARY_ALLOWANCE = 700
COUNT_BATCH = 10  # fold by count only once this many messages have left the window


def shrink_tool_result(content: str) -> str:
    """An excerpt of an older tool result; the full result stays in the chat."""
    if len(content) <= EXCERPT_CHARS:
        return content
    return content[:EXCERPT_CHARS] + f"\n[… {len(content) - EXCERPT_CHARS:,} characters shortened for the model]"


@dataclass(frozen=True)
class FoldPlan:
    """Older messages to fold into the summary, and why."""

    fold: list[dict[str, Any]]
    reason: Literal["size", "count"]


def _drop_leading_tools(window: list[dict[str, Any]]) -> list[dict[str, Any]]:
    # Never open the window in the middle of a tool exchange: a tool result without the
    # call that produced it is meaningless (and rejected by OpenAI-compatible APIs).
    start = 0
    while start < len(window) and window[start]["role"] == "tool":
        start += 1
    return window[start:]


def _after_summary(history: Iterable[dict[str, Any]], summary: dict[str, Any] | None) -> list[dict[str, Any]]:
    usable = _answered_calls_only([m for m in history if _usable(m)])
    if summary is None:
        return usable
    through = summary["through_message_id"]
    return [m for m in usable if (m.get("id") or 0) > through]


def _latest_user(messages: list[dict[str, Any]]) -> int | None:
    for index in range(len(messages) - 1, -1, -1):
        if messages[index]["role"] == "user":
            return index
    return None


def _window(usable: list[dict[str, Any]], max_messages: int) -> list[dict[str, Any]]:
    """The last ``max_messages`` messages, but never starting after the latest request: the cap
    applies to older messages only, so a long agent turn cannot push out its own goal.

    The window moves on in batches, not with every message: a prompt whose beginning changes has to
    be read again from the start by the model."""
    batch = max(1, min(COUNT_BATCH, max_messages // 2))
    start = max(0, len(usable) - max_messages) // batch * batch if max_messages > 0 else len(usable)
    latest = _latest_user(usable)
    if latest is not None:
        start = min(start, latest)
    return _drop_leading_tools(usable[start:])


def _unseen(messages: list[dict[str, Any]], end: int) -> int:
    """Where the newest tool results before ``end`` begin: those of the last step with tool calls."""
    for index in range(end - 1, -1, -1):
        if messages[index]["role"] == "assistant" and messages[index].get("tool_calls"):
            return index
    return end


def _shorten(message: dict[str, Any]) -> dict[str, Any]:
    return {**message, "content": shrink_tool_result(message["content"])}


def _shrunk(messages: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Every tool result but the newest step's becomes an excerpt (stage 1: no model call)."""
    newest = _unseen(messages, len(messages))
    return [_shorten(m) if m["role"] == "tool" and i < newest else m for i, m in enumerate(messages)]


def _relieved(messages: list[dict[str, Any]], overhead: int, budget: int) -> list[dict[str, Any]]:
    """Shorten older tool results only when the prompt passes TRIGGER of the budget, oldest first and
    down to TARGET, so it then stays unchanged for many steps: models keep what they have read only
    while the beginning of the prompt is the same (seen live: 20 s of re-reading per step).

    The history is replayed prompt by prompt, so the same results are shortened at every later step
    and in later replies, without having to remember which."""
    result = list(messages)
    total = overhead
    whole: list[int] = []  # tool results still complete, oldest first
    for i, message in enumerate(messages):
        total += estimate_messages([_to_chat(message)])
        if message["role"] == "tool" and len(message["content"]) > EXCERPT_CHARS:
            whole.append(i)
        prompt_ends_here = i + 1 == len(messages) or messages[i + 1]["role"] == "assistant"
        if not prompt_ends_here or total <= TRIGGER * budget:
            continue
        newest = _unseen(messages, i + 1)
        while whole and whole[0] < newest and total > TARGET * budget:
            index = whole.pop(0)
            before = estimate_text(result[index]["content"])
            result[index] = _shorten(result[index])
            total -= before - estimate_text(result[index]["content"])
    return result


def _render(messages: list[dict[str, Any]], system_prompt: str, summary: dict[str, Any] | None) -> list[ChatMessage]:
    head = []
    prompt = system_prompt.strip()
    if prompt:
        head.append(ChatMessage("system", prompt))
    if summary is not None:
        head.append(ChatMessage("system", f"{SUMMARY_PREFIX}\n\n{summary['content']}"))
    return head + [_to_chat(m) for m in messages]


def build_context(
    history: Iterable[dict[str, Any]],
    *,
    system_prompt: str,
    max_messages: int,
    summary: dict[str, Any] | None = None,
    budget: int | None = None,
    aside: str = "",
) -> list[ChatMessage]:
    """What is sent to the model: the system prompt, the summary of folded messages (if any),
    and the most recent messages. With a ``budget`` (tokens) older tool results are shortened when
    the prompt gets too big, then the oldest messages before the latest request are left out until it
    fits. ``aside`` (passages found for the latest request) goes with that request, not into the system
    prompt, so everything before it stays the same from reply to reply."""
    usable = _after_summary(history, summary)
    if budget is None:
        window = _drop_leading_tools(usable[-max_messages:] if max_messages > 0 else [])
        return _render(_with_aside(window, aside), system_prompt, summary)
    window = _with_aside(_window(usable, max_messages), aside)
    window = _relieved(window, estimate_messages(_render([], system_prompt, summary)), budget)
    while estimate_messages(_render(window, system_prompt, summary)) > budget:
        latest = _latest_user(window)
        if not latest:  # nothing before the latest request is left to drop
            break
        window = _drop_leading_tools(window[1:])
    return _render(_fit_newest_results(window, system_prompt, summary, budget), system_prompt, summary)


def _with_aside(window: list[dict[str, Any]], aside: str) -> list[dict[str, Any]]:
    latest = _latest_user(window)
    if not aside or latest is None:
        return window
    message = window[latest]
    return [*window[:latest], {**message, "content": f"{message['content']}\n\n{aside}"}, *window[latest + 1 :]]


def _fit_newest_results(
    window: list[dict[str, Any]], system_prompt: str, summary: dict[str, Any] | None, budget: int
) -> list[dict[str, Any]]:
    """Last resort when the current turn alone is too big: excerpts of the older results, then as much
    of the newest step's results as still fits (the longest give way first), rather than let the model
    cut the front of the prompt (the request)."""
    if estimate_messages(_render(window, system_prompt, summary)) <= budget:
        return window
    window = _shrunk(window)
    newest = _unseen(window, len(window))
    order = sorted((i for i, m in enumerate(window) if m["role"] == "tool" and i > newest), key=lambda i: -len(window[i]["content"]))
    for index in order:
        over = estimate_messages(_render(window, system_prompt, summary)) - budget
        if over <= 0:
            break
        content = window[index]["content"]
        keep = max(EXCERPT_CHARS, len(content) - math.ceil((over + 20) * CHARS_PER_TOKEN))
        if keep < len(content):
            shortened = content[:keep] + f"\n[… {len(content) - keep:,} characters shortened for the model]"
            window = [*window[:index], {**window[index], "content": shortened}, *window[index + 1 :]]
    return window


def plan_fold(
    history: Iterable[dict[str, Any]],
    *,
    system_prompt: str,
    max_messages: int,
    summary: dict[str, Any] | None,
    budget: int,
) -> FoldPlan | None:
    """Which older messages to fold into a new summary, or None when the context is fine.

    Folds when the prompt (after shortening old tool results) passes TRIGGER of the budget, or
    when COUNT_BATCH messages have left the count window. Folds the fewest messages that bring
    the rest under TARGET of the budget and within ``max_messages``; never splits a tool call
    from its result, never folds the latest request or anything after it."""
    if budget < LOW_BUDGET:
        return None  # the tools fill the context: folding gains nothing (the owner is told instead)
    usable = _after_summary(history, summary)
    latest = _latest_user(usable)
    if not latest:
        return None

    window = _window(usable, max_messages)
    size = estimate_messages(_render(_shrunk(window), system_prompt, summary))
    outside = max(0, min(latest, len(usable) - max_messages))
    if size > TRIGGER * budget:
        reason: Literal["size", "count"] = "size"
    elif outside >= COUNT_BATCH:
        reason = "count"
    else:
        return None

    placeholder = {"content": "x" * int(SUMMARY_ALLOWANCE * CHARS_PER_TOKEN)}
    cut = latest  # fold everything before the latest request if nothing smaller is enough
    for k in range(1, latest + 1):
        if usable[k]["role"] == "tool":
            continue  # the cut would separate a call from its result
        rest = usable[k:]
        if len(rest) <= max_messages and (
            estimate_messages(_render(_shrunk(rest), system_prompt, placeholder)) <= TARGET * budget
        ):
            cut = k
            break
    return FoldPlan(fold=usable[:cut], reason=reason)
