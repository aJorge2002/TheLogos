"""What a reply cost, what the computer is doing, and which conversations are chats (schema v11)."""

import json
import sqlite3

import anyio
import httpx

from backend import hardware
from backend.mnemosyne.store import SCHEMA_VERSION, Mnemosyne
from backend.nous import OllamaProvider, StreamEvent
from backend.nous.metrics import ReplyClock
from backend.tests.conftest import read_events

REPORTED = {"prompt_eval_count": 1200, "eval_count": 90, "eval_duration": 6_000_000_000, "load_duration": 2_500_000_000, "total_duration": 1}


def test_metrics_are_measured_or_left_out():
    ticks = iter([10.0, 10.8, 12.0])
    clock = ReplyClock(16384, now=lambda: next(ticks))
    clock.saw("done")  # not output: does not count as the first token
    clock.saw("thinking")
    clock.saw("content")
    assert clock.metrics(REPORTED) == {
        "duration_ms": 2000, "first_token_ms": 800, "context_size": 16384, "prompt_tokens": 1200,
        "completion_tokens": 90, "tokens_per_second": 15.0, "load_ms": 2500,
    }
    # A provider that reports nothing gets times only: no estimated speed, no zero.
    ticks = iter([0.0, 1.0])
    assert ReplyClock(None, now=lambda: next(ticks)).metrics({"eval_count": 0, "eval_duration": "soon"}) == {"duration_ms": 1000, "completion_tokens": 0}


def test_a_reply_keeps_its_metrics(client, provider):
    async def measured(model, messages, options, tools=None):
        yield StreamEvent("content", "Hello")
        yield StreamEvent("done", stats=REPORTED)

    provider.stream_chat = measured
    provider.ctx = 8192
    conversation = client.post("/api/conversations", json={}).json()["id"]
    with client.stream("POST", f"/api/conversations/{conversation}/messages", json={"content": "Hi"}) as response:
        done = read_events(response)[-1]
    assert done["message"]["stats"]["tokens_per_second"] == 15.0 and done["message"]["stats"]["context_size"] == 8192
    stored = client.get(f"/api/conversations/{conversation}").json()["messages"][-1]
    assert stored["stats"] == done["message"]["stats"]


def test_ollama_says_which_models_are_in_memory():
    body = {"models": [{"name": "qwen3:8b", "size": 6_264_822_168, "size_vram": 6_000_000_000, "context_length": 16384, "expires_at": "2026-12-24T14:00:00-08:00"}, {"bad": 1}]}

    def loaded(handler):
        return anyio.run(OllamaProvider("http://127.0.0.1:11434", transport=httpx.MockTransport(handler)).loaded_models)

    assert loaded(lambda r: httpx.Response(200, json=body)) == [
        {"name": "qwen3:8b", "provider": "ollama", "size_bytes": 6_264_822_168, "gpu_bytes": 6_000_000_000, "context_length": 16384, "expires_at": "2026-12-24T14:00:00-08:00"}
    ]
    # Status must never fail because Ollama is away or older.
    assert loaded(lambda r: httpx.Response(404)) == [] and loaded(lambda r: httpx.Response(200, text="?")) == []


def test_runtime_reports_what_is_happening(client, app):
    prospect = app.state.prospects.create({"name": "Crumb & Co", "follow_up_on": "2020-01-01"})
    order = app.state.company.orders.create("web_studio", "build_site", prospect_id=prospect["id"], not_before="2999-01-01")
    app.state.company.current["web_studio"] = order["id"]
    app.state.plans.create(title="Briefing", goal="Know the day", steps=[{"title": "Look", "instruction": "Look at the notes"}])
    app.state.company.stage["web_studio"] = "thinking"
    runtime = client.get("/api/runtime").json()
    assert runtime["models"] == []  # this provider does not say
    assert runtime["working"][0]["prospect_name"] == "Crumb & Co" and runtime["working"][0]["stage"] == "thinking"
    assert runtime["attention"] == {"plans": 1, "follow_ups": 1, "drafts": 0, "orders": 0}
    assert runtime["memory"] is None or runtime["memory"]["total_bytes"] >= runtime["memory"]["available_bytes"] > 0


def test_hardware_that_cannot_be_read_is_left_out(monkeypatch):
    monkeypatch.setattr(hardware.sys, "platform", "linux")
    monkeypatch.setattr(hardware.Path, "read_text", lambda self: (_ for _ in ()).throw(OSError()))
    assert hardware.memory() is None


def test_department_transcripts_stay_out_of_the_chat_history(client, app):
    chat = client.post("/api/conversations", json={}).json()
    transcript = app.state.store.create_conversation("Web Studio · Crumb & Co", origin="department")
    assert [c["id"] for c in client.get("/api/conversations").json()] == [chat["id"]]
    opened = client.get(f"/api/conversations/{transcript['id']}").json()  # still readable from its work order
    assert opened["origin"] == "department"


def test_migration_to_v11_sorts_transcripts_from_chats_and_loses_nothing(tmp_path):
    path = tmp_path / "logos.db"
    Mnemosyne(path)
    conn = sqlite3.connect(path)
    conn.executescript("ALTER TABLE messages DROP COLUMN stats; ALTER TABLE conversations DROP COLUMN origin; PRAGMA user_version = 10;")
    rows = [
        (1, "Palm trees", "Why do fronds brown?"),
        (2, "Web Studio · Crumb & Co", "Today is Tuesday 1 December 2026 (2026-12-01).\nYou write the copy"),  # an earlier attempt
        (3, "Web Studio · ideas", "What should Web Studio do next?"),  # a chat that only sounds like one
        (4, "Renamed by the owner", "Today is Tuesday 1 December 2026"),  # linked to a work order
    ]
    for id_, title, text in rows:
        conn.execute("INSERT INTO conversations (id, title, activity, created_at, updated_at) VALUES (?, ?, ?, 'x', 'x')", (id_, title, id_))
        conn.execute("INSERT INTO messages (conversation_id, role, content, created_at) VALUES (?, 'user', ?, 'x')", (id_, text))
    conn.execute("INSERT INTO work_orders (department, kind, conversation_id, created_at) VALUES ('web_studio', 'build_site', 4, 'x')")
    conn.commit()
    conn.close()
    store = Mnemosyne(path)
    assert store.stats()["schema_version"] == SCHEMA_VERSION
    assert [c["id"] for c in store.list_conversations("chat")] == [3, 1]
    assert [c["id"] for c in store.list_conversations("department")] == [4, 2]
    assert len(store.list_conversations()) == 4 and store.get_messages(2)[0]["content"].startswith("Today is")
    assert (tmp_path / "logos.v10-backup.db").is_file()
