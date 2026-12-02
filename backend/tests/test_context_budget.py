"""Size-aware context: estimates, budget, shrinking old tool results, choosing what to fold."""

import json

from backend.nous import ChatMessage, ToolCall, ToolSpec
from backend.nous.context import estimate_messages, estimate_text, estimate_tools, prompt_budget


def test_estimate_text_rounds_up():
    assert estimate_text("") == 0
    assert estimate_text("abcd") == 2  # 4 / 3.5 → 1.14 → 2
    assert estimate_text("x" * 35) == 10


def test_estimate_messages_counts_images_and_calls():
    msgs = [
        ChatMessage("user", "x" * 35, images=("b64",)),
        ChatMessage("assistant", "", tool_calls=(ToolCall("c1", "read_file", {"path": "a.md"}),)),
    ]
    expected = (10 + 768 + 4) + (estimate_text("read_file") + estimate_text(json.dumps({"path": "a.md"})) + 4)
    assert estimate_messages(msgs) == expected


def test_estimate_tools_none_is_zero():
    assert estimate_tools(None) == 0
    assert estimate_tools([]) == 0


def test_prompt_budget_reserves_reply_and_tools():
    assert prompt_budget(16384, None) == 16384 - 2048
    assert prompt_budget(4096, None) == 4096 - 1024
    specs = [ToolSpec("t", "d" * 350, {})]
    assert estimate_tools(specs) > 100
    assert prompt_budget(16384, specs) == 16384 - 2048 - estimate_tools(specs)
