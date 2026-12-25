"""Compaction inside the agent turn: condense before a model call when the chat outgrows its context."""

import json

import anyio
import pytest

from backend.mnemosyne import Mnemosyne
from backend.nous import GenerationOptions, ProviderError, StreamEvent, ToolCall, estimate_messages
from backend.nous import compaction
from backend.praxis import ApprovalBroker, Permissions, default_tools, save_permissions
from backend.praxis.agent import ToolRuntime, run_turn
from backend.tests.conftest import FakeProvider, read_events

pytestmark = pytest.mark.anyio

CONDENSING = "Condensing earlier messages…"
FALLBACK = "Could not condense earlier messages; the oldest were left out."


def seed(tmp_path, n=20, size=2000, last="And now?"):
    store = Mnemosyne(tmp_path / "logos.db")
    conv = store.create_conversation()
    for i in range(n):
        store.add_message(conv["id"], "user" if i % 2 == 0 else "assistant", f"m{i} " + "z" * size)
    store.add_message(conv["id"], "user", last)
    assistant = store.add_message(conv["id"], "assistant", "", status="streaming")
    return store, conv["id"], assistant


async def run(store, cid, assistant, provider, ctx, runtime=None, max_messages=20):
    events = []
    async for line in run_turn(
        store=store,
        provider=provider,
        model="m",
        options=GenerationOptions(num_ctx=ctx),
        conversation_id=cid,
        assistant=assistant,
        start_event={"type": "start"},
        system_prompt="Be wise.",
        max_messages=max_messages,
        runtime=runtime,
        ctx=ctx,
    ):
        events.append(json.loads(line))
    return events


def types(events):
    return [e["type"] for e in events]


class Summariser(FakeProvider):
    """Answers every summary call (thinking off, no tools) with SUMMARY-<n>; replies follow the script."""

    def __init__(self, prefix="SUMMARY"):
        super().__init__()
        self.prefix = prefix
        self.summaries = 0

    async def stream_chat(self, model, messages, options, tools=None):
        if options.think is False:
            self.calls.append({"model": model, "messages": messages, "options": options, "tools": tools})
            self.summaries += 1
            yield StreamEvent("content", f"{self.prefix}-{self.summaries}")
            yield StreamEvent("done")
            return
        async for event in super().stream_chat(model, messages, options, tools):
            yield event

    def replies(self):
        return [c for c in self.calls if c["options"].think is not False]


async def test_small_chat_no_compaction(tmp_path):
    store, cid, assistant = seed(tmp_path, n=4, size=10)
    provider = FakeProvider()
    events = await run(store, cid, assistant, provider, ctx=16384)
    assert types(events) == ["start", "delta", "delta", "done"]
    assert len(provider.calls) == 1 and store.latest_summary(cid) is None


async def test_without_ctx_behaviour_is_unchanged(tmp_path):
    store, cid, assistant = seed(tmp_path)
    provider = FakeProvider()
    events = await run(store, cid, assistant, provider, ctx=None)
    assert "compacted" not in types(events) and len(provider.calls) == 1


async def test_size_trigger_compacts_then_answers(tmp_path):
    store, cid, assistant = seed(tmp_path)
    provider = Summariser()
    provider.script = [{"chunks": ["Answer"]}]
    events = await run(store, cid, assistant, provider, ctx=8192)
    assert types(events) == ["start", "notice", "compacted", "delta", "done"]
    assert events[1]["text"] == CONDENSING
    row = store.latest_summary(cid)
    assert row["content"] == f"SUMMARY-{provider.summaries}" and events[2]["summary"]["id"] == row["id"]
    sent = provider.replies()[0]["messages"]
    assert sent[0].content == "Be wise." and sent[1].content.endswith(row["content"])
    assert sent[-1].content == "And now?"
    assert provider.calls[0]["options"] == GenerationOptions(temperature=0.2, num_ctx=8192, think=False)
    assert estimate_messages(sent) <= 8192 - 2048


async def test_no_retrigger_on_next_tool_step(tmp_path):
    store, cid, assistant = seed(tmp_path)
    provider = Summariser()
    provider.script = [
        {"tool_calls": [ToolCall("c1", "nonexistent", {})]},
        {"tool_calls": [ToolCall("c2", "nonexistent", {})]},
        {"chunks": ["Answer"]},
    ]
    events = await run(store, cid, assistant, provider, ctx=8192)
    assert types(events).count("compacted") == 1
    assert len(provider.replies()) == 3 and events[-1]["type"] == "done"


async def test_second_compaction_chains_previous_summary(tmp_path):
    store, cid, assistant = seed(tmp_path)
    provider = Summariser("FIRST")
    provider.script = [{"chunks": ["Answer"]}]
    await run(store, cid, assistant, provider, ctx=8192)
    first = store.latest_summary(cid)["content"]
    for i in range(20):  # the chat grows again
        store.add_message(cid, "user" if i % 2 == 0 else "assistant", f"n{i} " + "q" * 2000)
    store.add_message(cid, "user", "Next?")
    assistant2 = store.add_message(cid, "assistant", "", status="streaming")
    provider.prefix, provider.calls = "SECOND", []
    provider.script = [{"chunks": ["Answer 2"]}]
    await run(store, cid, assistant2, provider, ctx=8192)
    opening = provider.calls[0]["messages"][-1].content
    assert opening.startswith("Previous summary:\n" + first)
    assert "m0 " not in opening  # covered messages are not folded twice
    contents = [s["content"] for s in store.list_summaries(cid)]
    assert contents[0] == first and contents[-1].startswith("SECOND")


async def test_summary_failure_falls_back_and_completes(tmp_path):
    store, cid, assistant = seed(tmp_path)
    provider = FakeProvider()
    provider.script = [{"error": ProviderError("boom")}, {"chunks": ["Answer"]}]
    events = await run(store, cid, assistant, provider, ctx=8192)
    assert types(events) == ["start", "notice", "notice", "delta", "done"]
    assert events[2]["text"] == FALLBACK
    assert store.latest_summary(cid) is None
    sent = provider.calls[1]["messages"]
    assert sent[-1].content == "And now?" and estimate_messages(sent) <= 8192 - 2048


async def test_oversized_user_message_errors_before_model_call(tmp_path):
    store, cid, assistant = seed(tmp_path, n=0, last="w" * 40_000)
    provider = FakeProvider()
    events = await run(store, cid, assistant, provider, ctx=8192)
    assert events[-1]["type"] == "error" and events[-1]["code"] == "context_too_small"
    assert events[-1]["status"] == 413
    assert events[-1]["detail"] == (
        "This message is too long for the current context size (8192 tokens). "
        "Attach it as a file instead, or raise the context size."
    )
    assert provider.calls == []
    assert store.get_messages(cid)[-1]["status"] == "error"


async def test_low_budget_notice_once_per_turn(tmp_path):
    store, cid, assistant = seed(tmp_path, n=0, last="hi")
    runtime = ToolRuntime(tools=default_tools(), permissions=Permissions(), broker=ApprovalBroker(timeout_s=5))
    provider = FakeProvider()
    provider.script = [{"tool_calls": [ToolCall("c1", "nonexistent", {})]}, {"chunks": ["Answer"]}]
    events = await run(store, cid, assistant, provider, ctx=2048, runtime=runtime)
    low = [e for e in events if e["type"] == "notice" and "too small for the tools" in e["text"]]
    assert len(low) == 1
    assert low[0]["text"] == "Context size 2048 is too small for the tools and memories; raise it in Settings."
    assert events[-1]["type"] == "done"


class StallingProvider(FakeProvider):
    """The summary call never answers; the turn is cancelled while it waits."""

    async def stream_chat(self, model, messages, options, tools=None):
        self.calls.append({"model": model, "messages": messages, "options": options, "tools": tools})
        await anyio.sleep(10)
        yield StreamEvent("content", "never")


async def test_cancel_during_summary_stores_nothing(tmp_path):
    store, cid, assistant = seed(tmp_path)
    provider = StallingProvider()
    events = []
    with anyio.move_on_after(0.2):
        async for line in run_turn(
            store=store, provider=provider, model="m", options=GenerationOptions(num_ctx=8192),
            conversation_id=cid, assistant=assistant, start_event={"type": "start"},
            system_prompt="", max_messages=20, runtime=None, ctx=8192,
        ):
            events.append(json.loads(line))
    assert types(events) == ["start", "notice"]
    assert store.latest_summary(cid) is None
    assert store.get_messages(cid)[-1]["status"] != "streaming"


# --- begin_turn resolves the context size ---------------------------------------------------------


def test_begin_turn_uses_the_models_context_size(client, provider, app):
    provider.ctx = 4096
    save_permissions(app.state.store, Permissions(tool_modes={"more_tools": "deny"}))  # every tool is described
    conv = client.post("/api/conversations").json()
    events = read_events(client.post(f"/api/conversations/{conv['id']}/messages", json={"content": "hi"}))
    low = [e for e in events if e["type"] == "notice" and "Context size 4096" in e["text"]]
    assert low and events[-1]["type"] == "done"
    assert provider.calls[-1]["options"].num_ctx is None  # the model keeps running at its own size


async def test_resolve_ctx_order():
    from backend.api.chat import resolve_ctx

    p = FakeProvider()
    p.ctx = 32768
    assert await resolve_ctx(p, "m", GenerationOptions(num_ctx=16384)) == 16384
    assert await resolve_ctx(p, "m", GenerationOptions()) == 32768
    p.ctx = None
    p.kind = "ollama"
    assert await resolve_ctx(p, "m", GenerationOptions()) == 4096
    p.kind = "openai"
    assert await resolve_ctx(p, "m", GenerationOptions()) == 8192


# --- review fixes -------------------------------------------------------------------------------


class FailingSummariser(FakeProvider):
    """Every summary call fails; replies follow the script."""

    def __init__(self):
        super().__init__()
        self.summary_attempts = 0

    async def stream_chat(self, model, messages, options, tools=None):
        if options.think is False:
            self.summary_attempts += 1
            raise ProviderError("summary failed")
            yield  # pragma: no cover - makes this an async generator
        async for event in super().stream_chat(model, messages, options, tools):
            yield event


async def test_failed_summary_is_not_retried_within_the_turn(tmp_path):
    store, cid, assistant = seed(tmp_path)
    provider = FailingSummariser()
    provider.script = [
        {"tool_calls": [ToolCall("c1", "nonexistent", {})]},
        {"tool_calls": [ToolCall("c2", "nonexistent", {})]},
        {"chunks": ["Answer"]},
    ]
    events = await run(store, cid, assistant, provider, ctx=8192)
    assert provider.summary_attempts == 1
    assert [e["text"] for e in events if e["type"] == "notice"] == [CONDENSING, FALLBACK]
    assert events[-1]["type"] == "done"


async def test_summary_sends_the_same_num_ctx_as_the_chat(tmp_path):
    store, cid, assistant = seed(tmp_path)
    provider = Summariser()
    provider.script = [{"chunks": ["Answer"]}]
    events = []
    async for line in run_turn(
        store=store, provider=provider, model="m", options=GenerationOptions(),  # the model's own size
        conversation_id=cid, assistant=assistant, start_event={"type": "start"},
        system_prompt="", max_messages=20, runtime=None, ctx=8192,
    ):
        events.append(json.loads(line))
    assert "compacted" in types(events)
    assert {c["options"].num_ctx for c in provider.calls} == {None}  # no reload between summary and reply


async def test_unworkable_budget_never_compacts_or_refuses(tmp_path):
    # Final review: no setting, no model num_ctx → 4096 with the tools → negative budget.
    store, cid, assistant = seed(tmp_path, last="w" * 6000)
    runtime = ToolRuntime(tools=default_tools(), permissions=Permissions(), broker=ApprovalBroker(timeout_s=5))
    provider = FakeProvider()
    provider.script = [{"chunks": ["Answer"]}]
    events = await run(store, cid, assistant, provider, ctx=2048, runtime=runtime)
    assert "compacted" not in types(events)
    assert all(e.get("text") != CONDENSING for e in events)
    assert events[-1]["type"] == "done"
    assert len(provider.calls) == 1
