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


# --- size-aware window and folding ------------------------------------------------------------

from backend.nous.context import FoldPlan, build_context, plan_fold, shrink_tool_result  # noqa: E402

BIG = "y" * 24_000


def msg(id, role, content="", **kw):
    return {"id": id, "role": role, "content": content, "status": "complete", **kw}


def call(id, call_id, name="read_file"):
    return msg(id, "assistant", "", tool_calls=[{"id": call_id, "name": name, "arguments": {"path": f"{call_id}.md"}}])


def result(id, call_id, content=BIG, name="read_file"):
    return msg(id, "tool", content, tool_call_id=call_id, tool_name=name)


def chat(n, size=10):
    """n alternating user/assistant messages, ids 1..n, ending on a user message when n is odd."""
    return [msg(i, "user" if i % 2 else "assistant", f"m{i} " + "z" * size) for i in range(1, n + 1)]


def test_shrink_tool_result_keeps_short_results():
    assert shrink_tool_result("short") == "short"
    assert shrink_tool_result("a" * 1200) == "a" * 1200


def test_shrink_tool_result_excerpt():
    out = shrink_tool_result("a" * 5000)
    assert out == "a" * 1200 + "\n[… 3,800 characters shortened for the model]"


def test_budget_none_keeps_todays_window():
    hist = chat(25)
    assert build_context(hist, system_prompt="S", max_messages=20, budget=None) == build_context(
        hist, system_prompt="S", max_messages=20
    )


def test_summary_replaces_covered_messages():
    hist = chat(7)
    ctx = build_context(hist, system_prompt="S", max_messages=20, summary={"through_message_id": 4, "content": "G"})
    assert [m.role for m in ctx[:2]] == ["system", "system"]
    assert ctx[1].content.startswith("Summary of earlier conversation (messages before this point are not shown to you):")
    assert ctx[1].content.endswith("\n\nG")
    texts = " ".join(m.content for m in ctx[2:])
    assert "m4 " not in texts and "m1 " not in texts and "m5 " in texts


def test_summary_without_system_prompt_comes_first():
    ctx = build_context(chat(3), system_prompt="", max_messages=20, summary={"through_message_id": 1, "content": "G"})
    assert ctx[0].role == "system" and ctx[0].content.endswith("G")


def test_old_tool_results_shrink_newest_whole():
    hist = [msg(1, "user", "go"), call(2, "a"), result(3, "a"), call(4, "b"), result(5, "b"), msg(6, "user", "and?")]
    ctx = build_context(hist, system_prompt="", max_messages=20, budget=8000)
    tools = [m for m in ctx if m.role == "tool"]
    assert "shortened for the model" in tools[0].content
    assert tools[1].content == BIG


def test_current_turn_tool_results_shrink_but_newest_whole():
    hist = [msg(1, "user", "big task")]
    for i in range(8):
        hist += [call(2 + 2 * i, f"c{i}"), result(3 + 2 * i, f"c{i}")]
    budget = 12_000
    ctx = build_context(hist, system_prompt="S", max_messages=200, budget=budget)
    tools = [m for m in ctx if m.role == "tool"]
    assert len(tools) == 8  # nothing in the current turn is dropped
    assert all("shortened" in t.content for t in tools[:-1]) and tools[-1].content == BIG
    assert ctx[1] == ChatMessage("user", "big task")
    assert estimate_messages(ctx) <= budget


def test_over_budget_drops_oldest_whole_exchanges_never_latest_user():
    hist = [msg(1, "user", "x" * 6000), call(2, "a"), result(3, "a", "r" * 6000), msg(4, "assistant", "x" * 6000), msg(5, "user", "now")]
    ctx = build_context(hist, system_prompt="S", max_messages=200, budget=2500)
    assert ctx[-1] == ChatMessage("user", "now")
    assert ctx[0] == ChatMessage("system", "S")
    assert ctx[1].role != "tool"  # never opens on an orphaned tool result
    assert estimate_messages(ctx) <= 2500


def test_plan_fold_none_when_small():
    assert plan_fold(chat(9), system_prompt="", max_messages=20, summary=None, budget=10_000) is None


def test_plan_fold_by_size_reaches_target():
    big = chat(41, size=1000)  # ~12K tokens
    plan = plan_fold(big, system_prompt="", max_messages=200, summary=None, budget=4000)
    assert isinstance(plan, FoldPlan) and plan.reason == "size"
    rest = [m for m in big if m["id"] > plan.fold[-1]["id"]]
    assert estimate_messages(build_context(rest, system_prompt="", max_messages=200, budget=4000)) <= 2000
    assert big[-1] not in plan.fold


def test_plan_fold_by_count_needs_ten_outside_window():
    assert plan_fold(chat(29), system_prompt="", max_messages=20, summary=None, budget=100_000) is None  # 9 outside
    plan = plan_fold(chat(31), system_prompt="", max_messages=20, summary=None, budget=100_000)
    assert plan.reason == "count"
    assert len(chat(31)) - len(plan.fold) <= 20


def test_plan_fold_never_splits_call_from_result():
    hist = []
    for i in range(10):
        hist += [msg(4 * i + 1, "user", "u" * 2000), call(4 * i + 2, f"c{i}"), result(4 * i + 3, f"c{i}", "r" * 3000), msg(4 * i + 4, "assistant", "ok")]
    hist.append(msg(41, "user", "next"))
    plan = plan_fold(hist, system_prompt="", max_messages=200, summary=None, budget=4000)
    folded_ids = {m["id"] for m in plan.fold}
    for m in hist:
        if m["role"] == "tool":
            caller = next(c for c in hist if c.get("tool_calls") and c["tool_calls"][0]["id"] == m["tool_call_id"])
            assert (m["id"] in folded_ids) == (caller["id"] in folded_ids)


def test_plan_fold_starts_after_existing_summary():
    big = chat(41, size=1000)
    plan = plan_fold(big, system_prompt="", max_messages=200, summary={"through_message_id": 10, "content": "G"}, budget=4000)
    assert plan is not None and min(m["id"] for m in plan.fold) == 11


def test_long_turn_keeps_latest_request_despite_count_cap():
    # Review finding: >19 messages after the request pushed the request out of a 20-message window.
    hist = [msg(1, "user", "old"), msg(2, "assistant", "ok"), msg(3, "user", "REQUEST")]
    next_id = 4
    for step in range(8):
        hist.append(msg(next_id, "assistant", "", tool_calls=[
            {"id": f"c{step}a", "name": "read_file", "arguments": {}},
            {"id": f"c{step}b", "name": "read_file", "arguments": {}},
        ]))
        hist += [result(next_id + 1, f"c{step}a", "a"), result(next_id + 2, f"c{step}b", "b")]
        next_id += 3
    for step in range(3):  # the window moves on in batches of 10, so the prompt's beginning stays the same
        hist.append(msg(next_id, "assistant", f"step {step}"))
        next_id += 1
    assert len(hist) == 30
    ctx = build_context(hist, system_prompt="s", max_messages=20, budget=100_000)
    assert ctx[1] == ChatMessage("user", "REQUEST")  # older messages give way to the cap
    assert build_context(hist[:-1], system_prompt="s", max_messages=20, budget=100_000)[1].content == "old"


def test_huge_current_turn_still_fits_by_shortening_the_newest_result():
    # Final review: at 8K, 8 results of 24K chars overflowed because the newest was always whole.
    hist = [msg(1, "user", "big task")]
    for i in range(8):
        hist += [call(2 + 2 * i, f"c{i}"), result(3 + 2 * i, f"c{i}")]
    budget = 4647
    ctx = build_context(hist, system_prompt="S", max_messages=200, budget=budget)
    assert estimate_messages(ctx) <= budget
    assert ctx[1] == ChatMessage("user", "big task")
    assert len([m for m in ctx if m.role == "tool"]) == 8
    newest = [m for m in ctx if m.role == "tool"][-1].content
    assert "shortened for the model" in newest and len(newest) > 1200  # it keeps as much as fits


def test_plan_fold_skips_when_budget_is_unworkable():
    # Final review: with the tools filling the context, folding gains nothing and ran on every reply.
    assert plan_fold(chat(3), system_prompt="", max_messages=20, summary=None, budget=-1228) is None
    assert plan_fold(chat(41, size=1000), system_prompt="", max_messages=200, summary=None, budget=900) is None
