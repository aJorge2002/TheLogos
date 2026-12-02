"""The summarising call that folds older messages (context compaction)."""

import anyio
import pytest

from backend.nous import GenerationOptions, ProviderError, StreamEvent, estimate_text
from backend.nous import compaction
from backend.nous.compaction import CompactionFailed, summarise
from backend.tests.conftest import FakeProvider

pytestmark = pytest.mark.anyio


def msg(id, role, content="", **kw):
    return {"id": id, "role": role, "content": content, "status": "complete", **kw}


HIST = [
    msg(1, "user", "Build a site for Ada's Bakery"),
    msg(2, "assistant", "", tool_calls=[{"id": "c1", "name": "read_file", "arguments": {"path": "notes.md"}}]),
    msg(3, "tool", "r" * 5000, tool_call_id="c1", tool_name="read_file"),
    msg(4, "assistant", "Done the hero section."),
]


def sent_transcript(provider, index=0):
    return provider.calls[index]["messages"][-1].content


async def test_summarise_returns_text_and_uses_settings():
    provider = FakeProvider()
    provider.script = [{"chunks": ["Goal: ", "x"]}]
    out = await summarise(provider, "m", ctx=16384, previous=None, messages=HIST)
    call = provider.calls[0]
    assert out == "Goal: x"
    assert call["tools"] is None
    assert call["options"] == GenerationOptions(temperature=0.2, num_ctx=16384, think=False)
    assert call["messages"][0].role == "system" and call["messages"][0].content == compaction.SUMMARY_PROMPT


async def test_transcript_names_speakers_and_shortens_tool_results():
    provider = FakeProvider()
    provider.script = [{"chunks": ["S"]}]
    await summarise(provider, "m", ctx=16384, previous=None, messages=HIST)
    text = sent_transcript(provider)
    assert "Owner: Build a site for Ada's Bakery" in text
    assert "The Logos: Done the hero section." in text
    assert '[called read_file {"path": "notes.md"}]' in text
    assert "Tool read_file result:" in text and "shortened for the model" in text
    assert "r" * 5000 not in text


async def test_previous_summary_is_in_transcript():
    provider = FakeProvider()
    provider.script = [{"chunks": ["S2"]}]
    await summarise(provider, "m", ctx=16384, previous="EARLIER SUMMARY", messages=HIST)
    assert sent_transcript(provider).startswith("Previous summary:\nEARLIER SUMMARY")


async def test_long_input_is_chunked_and_chained():
    provider = FakeProvider()
    provider.script = [{"chunks": ["FIRST"]}] + [{"chunks": [f"S{i}"]} for i in range(2, 20)]
    many = [msg(i, "user" if i % 2 else "assistant", "w" * 2000) for i in range(1, 9)]
    out = await summarise(provider, "m", ctx=2048, previous=None, messages=many)
    assert len(provider.calls) >= 2
    assert "Previous summary:\nFIRST" in sent_transcript(provider, 1)
    assert out == f"S{len(provider.calls)}"  # the last chunk's summary carries everything
    assert all(estimate_text(c["messages"][-1].content) <= 2048 // 2 for c in provider.calls)


async def test_empty_result_raises():
    provider = FakeProvider()
    provider.script = [{"chunks": ["   "]}]
    with pytest.raises(CompactionFailed):
        await summarise(provider, "m", ctx=16384, previous=None, messages=HIST)


async def test_provider_error_raises_compaction_failed():
    provider = FakeProvider()
    provider.script = [{"error": ProviderError("boom")}]
    with pytest.raises(CompactionFailed):
        await summarise(provider, "m", ctx=16384, previous=None, messages=HIST)


class SlowProvider(FakeProvider):
    def __init__(self, delay):
        super().__init__()
        self.delay = delay

    async def stream_chat(self, model, messages, options, tools=None):
        self.calls.append({"model": model, "messages": messages, "options": options, "tools": tools})
        await anyio.sleep(self.delay)
        yield StreamEvent("content", "late")
        yield StreamEvent("done")


async def test_idle_timeout_raises(monkeypatch):
    monkeypatch.setattr(compaction, "IDLE_TIMEOUT_S", 0.05)
    with pytest.raises(CompactionFailed):
        await summarise(SlowProvider(0.5), "m", ctx=16384, previous=None, messages=HIST)


async def test_total_timeout_raises(monkeypatch):
    monkeypatch.setattr(compaction, "TOTAL_TIMEOUT_S", 0.05)
    with pytest.raises(CompactionFailed):
        await summarise(SlowProvider(0.5), "m", ctx=16384, previous=None, messages=HIST)


async def test_cancellation_is_not_swallowed():
    with anyio.move_on_after(0.05) as scope:
        await summarise(SlowProvider(0.5), "m", ctx=16384, previous=None, messages=HIST)
    assert scope.cancelled_caught
