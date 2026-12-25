"""Quick answers: a stable prompt, reasoning only when it helps, chats before background work, preloading."""

import json

import anyio
import httpx
import pytest

from backend.config import AppConfig
from backend.mnemosyne import Mnemosyne
from backend.nous import GenerationOptions, OllamaProvider, StreamEvent
from backend.nous.context import build_context
from backend.nous.priority import ChatFirst
from backend.praxis.agent import run_turn
from backend.praxis.selection import simple, small_talk
from backend.services import resolve_model
from backend.schemas import AppSettings
from backend.tests.conftest import FakeProvider, read_events


def ask(client, text, cid=None):
    cid = cid or client.post("/api/conversations").json()["id"]
    return cid, read_events(client.post(f"/api/conversations/{cid}/messages", json={"content": text}))


# --- one short model call for ordinary messages -----------------------------------------------------


def test_a_greeting_is_one_model_call_without_reasoning_or_a_search(client, provider, app):
    searched = []

    async def relevant(query):
        searched.append(query)
        return []

    app.state.knowledge.relevant = relevant
    ask(client, "hi")
    assert len(provider.calls) == 1 and searched == []
    assert provider.calls[0]["options"].think is False


@pytest.mark.parametrize("text", ["What is 17 * 23?", "Compare SQLite and Postgres", "How many eggs are in 3 dozen?", "Plan my week", "word " * 60])
def test_messages_that_need_thought_keep_the_models_reasoning(client, provider, text):
    assert not simple(text)
    ask(client, text)
    assert provider.calls[-1]["options"].think is None


@pytest.mark.parametrize("text", ["What should I change first?", "Which tea is best in the evening?", "Tell me about Kyoto", "Build a website for Juniper & Rye. Phone 0117 496 0000", "Read every note in my vault"])
def test_advice_and_facts_are_answered_straight_away(text):
    assert simple(text)


def test_reasoning_can_be_set_to_always_or_never(client, provider):
    assert client.get("/api/settings").json()["reasoning"] == "auto"
    client.patch("/api/settings", json={"reasoning": "always"})
    ask(client, "hi")
    assert provider.calls[-1]["options"].think is None
    client.patch("/api/settings", json={"reasoning": "never"})
    ask(client, "Compare SQLite and Postgres")
    assert provider.calls[-1]["options"].think is False


def test_small_talk_is_only_small_talk():
    assert all(small_talk(t) for t in ("hi", "Thanks a lot!", "Good morning", "ok, thank you"))
    assert not any(small_talk(t) for t in ("hi, what are our prices?", "Thanks Mara", "flour"))


@pytest.mark.parametrize("text, wanted", [
    ("Which file in my folder mentions the oven?", False), ("Read budget.txt", False), ("What does my lease document say?", True),
])
def test_passages_from_notes_do_not_stand_in_for_a_folder(client, app, provider, text, wanted):
    # Seen live: asked to look in a folder, the model quoted a similar note and never opened the folder.
    searched = []

    async def relevant(query):
        searched.append(query)
        return []

    app.state.knowledge.relevant = relevant
    ask(client, text)
    assert bool(searched) is wanted


def test_the_reply_starts_before_the_search(client, app, provider):
    order = []

    async def relevant(query):
        order.append("search")
        return []

    app.state.knowledge.relevant = relevant
    original = app.state.store.get_conversation

    def seen(cid):  # the start event reads the conversation
        order.append("start")
        return original(cid)

    app.state.store.get_conversation = seen
    _, events = ask(client, "Tell me about the harbour")
    assert events[0]["type"] == "start" and order[-1] == "search"


# --- the beginning of the prompt stays the same from reply to reply -----------------------------------


def test_the_next_message_only_adds_to_the_prompt(client, provider):
    cid, _ = ask(client, "Tell me about tea")
    first = provider.calls[-1]
    ask(client, "And coffee", cid)
    second = provider.calls[-1]
    assert second["messages"][: len(first["messages"])] == first["messages"]
    assert second["tools"] == first["tools"]


def test_passages_go_with_the_request():
    history = [{"id": 1, "role": "user", "content": "Old"}, {"id": 2, "role": "assistant", "content": "Yes"}, {"id": 3, "role": "user", "content": "New"}]
    context = build_context(history, system_prompt="S", max_messages=20, budget=5000, aside="[1] A passage")
    assert [m.content for m in context] == ["S", "Old", "Yes", "New\n\n[1] A passage"]


# --- chats go before background work -------------------------------------------------------------------


class Slow(FakeProvider):
    """Reasons for a while before it answers."""

    async def stream_chat(self, model, messages, options, tools=None):
        self.calls.append(messages)
        for _ in range(5):
            await anyio.sleep(0.02)
            yield StreamEvent("thinking", "hm ")
        yield StreamEvent("content", "Done.")
        await anyio.sleep(0.05)
        yield StreamEvent("content", " Really.")
        yield StreamEvent("done", stats={})


async def background(tmp_path, turns, provider, on_event):
    store = Mnemosyne(tmp_path / "logos.db")
    conv = store.create_conversation()
    store.add_message(conv["id"], "user", "Write the copy")
    assistant = store.add_message(conv["id"], "assistant", "", status="streaming")
    events = []
    async for line in run_turn(
        store=store, provider=provider, model="m", options=GenerationOptions(), conversation_id=conv["id"], assistant=assistant,
        start_event={"type": "start"}, system_prompt="", max_messages=20, runtime=None, turns=turns, background=True,
    ):
        events.append(json.loads(line))
        on_event(events)
    return store.get_messages(conv["id"]), events


@pytest.mark.anyio
async def test_background_work_waits_for_a_chat(tmp_path):
    turns, provider = ChatFirst(grace_s=0), Slow()
    turns.enter()
    calls_while_chatting = []

    def on_event(events):
        if len(events) == 3:
            calls_while_chatting.append(len(provider.calls))
            turns.leave()

    messages, events = await background(tmp_path, turns, provider, on_event)
    assert calls_while_chatting == [0]
    assert events[-1]["message"]["content"] == "Done. Really."


@pytest.mark.anyio
async def test_background_work_that_has_not_begun_its_answer_gives_way(tmp_path):
    turns, provider = ChatFirst(grace_s=0), Slow()

    def on_event(events):
        kinds = [e["type"] for e in events]
        if kinds.count("thinking") == 2 and turns.active == 0 and "waiting" not in kinds:
            turns.enter()
        elif kinds[-1] == "waiting" and turns.active:
            turns.leave()

    messages, events = await background(tmp_path, turns, provider, on_event)
    assert len(provider.calls) == 2 and provider.calls[0] == provider.calls[1]  # the same question, asked again
    assert provider.closed == 0 and [m["role"] for m in messages] == ["user", "assistant"]
    assert messages[-1]["content"] == "Done. Really." and messages[-1]["thinking"] == "hm " * 5


@pytest.mark.anyio
async def test_background_work_that_is_writing_finishes(tmp_path):
    turns, provider = ChatFirst(grace_s=0), Slow()

    def on_event(events):
        if events[-1]["type"] == "delta" and turns.active == 0:
            turns.enter()

    _, events = await background(tmp_path, turns, provider, on_event)
    assert len(provider.calls) == 1 and events[-1]["type"] == "done"


def test_a_chat_never_waits_and_lets_go_afterwards(client, app):
    ask(client, "hi")
    assert app.state.turns.active == 0 and not app.state.turns.busy


# --- Ollama ----------------------------------------------------------------------------------------------


def recording(seen, **extra):
    def handler(request):
        body = json.loads(request.content) if request.content else {}
        seen.append((request.url.path, body))
        if request.url.path == "/api/chat":
            return httpx.Response(200, text='{"message":{"content":"Hi"},"done":true,"prompt_eval_count":9,"prompt_eval_duration":2000000}\n')
        if request.url.path == "/api/ps":
            return httpx.Response(200, json={"models": extra.get("loaded", [])})
        if request.url.path == "/api/tags":
            return httpx.Response(200, json={"models": [{"name": "m"}]})
        return httpx.Response(200, json={})

    return httpx.MockTransport(handler)


@pytest.mark.anyio
@pytest.mark.parametrize("given, sent", [("30m", "30m"), ("-1", -1), ("0", 0)])
async def test_the_model_is_kept_in_memory(given, sent):
    seen = []
    provider = OllamaProvider("http://127.0.0.1:11434", transport=recording(seen), keep_alive=given)
    events = [e async for e in provider.stream_chat("m", [], GenerationOptions())]
    assert seen[0][1]["keep_alive"] == sent
    assert events[-1].stats["prompt_eval_duration"] == 2_000_000


@pytest.mark.anyio
async def test_the_list_of_models_is_not_asked_for_with_every_message():
    seen = []
    provider = OllamaProvider("http://127.0.0.1:11434", transport=recording(seen))

    class Registry:
        def all(self):
            return [provider]

        def get(self, _):
            return provider

    for _ in range(3):
        assert (await resolve_model(Registry(), AppSettings(), None, "m"))[1] == "m"
    assert len(seen) == 1


@pytest.fixture
def ollama_app(tmp_path):
    from fastapi.testclient import TestClient

    from backend.app import create_app
    from backend.nous import ProviderRegistry

    def make(loaded=(), **config):
        seen = []
        provider = OllamaProvider("http://127.0.0.1:11434", transport=recording(seen, loaded=list(loaded)), keep_alive="30m")
        app = create_app(AppConfig(data_dir=tmp_path / "data", frontend_dist=None, **config), ProviderRegistry([provider]))
        client = TestClient(app, base_url="http://127.0.0.1")  # no lifespan: nothing runs in the background
        return client, app, lambda: [body for path, body in seen if path == "/api/generate"]

    return make


def test_opening_the_chat_loads_its_model_at_the_size_replies_use(ollama_app):
    client, _, loads = ollama_app()
    client.patch("/api/settings", json={"num_ctx": 16384})
    assert client.post("/api/models/load", json={"provider": "ollama", "model": "m"}).json() == {"status": "loaded"}
    assert loads() == [{"model": "m", "keep_alive": "30m", "options": {"num_ctx": 16384}}]


def test_nothing_is_loaded_when_it_is_there_not_wanted_or_in_the_way(ollama_app):
    body = {"provider": "ollama", "model": "m"}
    client, _, loads = ollama_app(loaded=[{"name": "m"}])
    assert client.post("/api/models/load", json=body).json()["status"] == "loaded" and loads() == []
    client, app, loads = ollama_app()
    app.state.company.current["web_studio"] = 7
    assert client.post("/api/models/load", json=body).json()["status"] == "busy" and loads() == []
    client, _, loads = ollama_app(preload=False)
    assert client.post("/api/models/load", json=body).json()["status"] == "not_needed" and loads() == []


def test_limits_come_from_the_environment():
    config = AppConfig.from_env({"LOGOS_MAX_STEPS": "5", "LOGOS_MAX_REPLY_SECONDS": "60", "LOGOS_KEEP_ALIVE": "2h", "LOGOS_PRELOAD": "0"})
    assert (config.max_steps, config.max_reply_s, config.keep_alive, config.preload) == (5, 60, "2h", False)
    assert AppConfig.from_env({}).max_steps == 32


@pytest.mark.anyio
async def test_a_long_file_can_be_read_on(tmp_path):
    from backend.praxis import default_tools
    from backend.praxis.files import FileSandbox
    from backend.praxis.tools import ToolContext, ToolError

    (tmp_path / "long.txt").write_text("a" * 100 + "THE END", encoding="utf-8")
    read = next(t for t in default_tools() if t.name == "read_file")
    context = ToolContext(FileSandbox([str(tmp_path)]))
    assert await read.run({"path": "long.txt", "offset": 100}, context) == "THE END"
    with pytest.raises(ToolError):
        await read.run({"path": "long.txt", "offset": 500}, context)
