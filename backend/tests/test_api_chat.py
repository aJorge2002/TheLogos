"""Streaming chat: events, persistence, errors, context and cancellation."""

import pytest
from fastapi.testclient import TestClient

from backend.api.chat import stream_reply
from backend.app import create_app
from backend.mnemosyne import Mnemosyne
from backend.nous import ChatMessage, GenerationOptions, ProviderError, ProviderRegistry, ProviderUnavailable
from backend.tests.conftest import FakeProvider, read_events


def new_conversation(client):
    return client.post("/api/conversations").json()["id"]


def send(client, conversation_id, **body):
    body.setdefault("content", "What is virtue?")
    return client.post(f"/api/conversations/{conversation_id}/messages", json=body)


def test_send_message_streams_and_persists(client):
    cid = new_conversation(client)
    response = send(client, cid, model="qwen3:8b")
    assert response.status_code == 200
    assert "application/x-ndjson" in response.headers["content-type"]

    events = read_events(response)
    assert [e["type"] for e in events] == ["start", "delta", "delta", "done"]
    start, done = events[0], events[-1]
    assert start["model"] == "qwen3:8b"
    assert start["provider"] == "ollama"
    assert start["user_message"]["content"] == "What is virtue?"
    assert start["assistant_message"]["status"] == "streaming"
    assert "".join(e["text"] for e in events if e["type"] == "delta") == "Hello World"
    assert done["message"]["content"] == "Hello World"
    assert done["message"]["status"] == "complete"
    assert done["stats"] == {"eval_count": 2}

    conversation = client.get(f"/api/conversations/{cid}").json()
    assert conversation["title"] == "What is virtue?"
    assert conversation["model"] == "qwen3:8b"
    assert [(m["role"], m["status"]) for m in conversation["messages"]] == [
        ("user", "complete"),
        ("assistant", "complete"),
    ]


def test_thinking_is_streamed_and_stored(app, provider, client):
    provider.thinking = ["Let me ", "reflect."]
    cid = new_conversation(client)
    events = read_events(send(client, cid))
    assert [e["type"] for e in events][:3] == ["start", "thinking", "thinking"]
    assert events[-1]["message"]["thinking"] == "Let me reflect."


def test_auto_title_only_for_first_message(client):
    cid = new_conversation(client)
    send(client, cid, content="  First   question\nwith more lines")
    send(client, cid, content="Second question")
    assert client.get(f"/api/conversations/{cid}").json()["title"] == "First question"


def test_long_first_message_title_is_truncated(client):
    cid = new_conversation(client)
    send(client, cid, content="word " * 40)
    title = client.get(f"/api/conversations/{cid}").json()["title"]
    assert len(title) <= 60
    assert title.endswith("…")


def test_explicit_title_is_not_overwritten(client):
    cid = client.post("/api/conversations", json={"title": "Mine"}).json()["id"]
    send(client, cid)
    assert client.get(f"/api/conversations/{cid}").json()["title"] == "Mine"


def test_default_model_falls_back_to_first_available(client, provider):
    cid = new_conversation(client)
    events = read_events(send(client, cid))
    assert events[0]["model"] == "logos-reasoning:latest"
    assert provider.calls[0]["model"] == "logos-reasoning:latest"


def test_default_model_from_settings(client, provider):
    client.patch("/api/settings", json={"default_model": "qwen3:8b"})
    cid = new_conversation(client)
    assert read_events(send(client, cid))[0]["model"] == "qwen3:8b"


def test_invalid_model_is_rejected_before_streaming(client, app):
    cid = new_conversation(client)
    response = send(client, cid, model="unknown")
    assert response.status_code == 400
    assert "Model unknown not available" in response.json()["detail"]
    assert response.json()["status"] == 400
    assert app.state.store.get_messages(cid) == []


def test_unknown_provider_is_rejected(client):
    cid = new_conversation(client)
    response = send(client, cid, provider="nope")
    assert response.status_code == 400


def test_provider_unavailable_before_streaming(config):
    down = FakeProvider(list_error=ProviderUnavailable("Cannot reach Ollama at http://127.0.0.1:11434"))
    app = create_app(config, ProviderRegistry([down]))
    with TestClient(app, base_url="http://127.0.0.1") as client:
        cid = new_conversation(client)
        response = send(client, cid)
    assert response.status_code == 503
    assert response.json()["code"] == "provider_unavailable"
    assert app.state.store.get_messages(cid) == []


def test_provider_failure_mid_stream(client, provider, app):
    provider.stream_error = ProviderError("Ollama error: out of memory")
    cid = new_conversation(client)
    events = read_events(send(client, cid))
    assert [e["type"] for e in events] == ["start", "delta", "delta", "error"]
    assert "out of memory" in events[-1]["detail"]
    assert events[-1]["status"] == 502
    stored = app.state.store.get_messages(cid)[-1]
    assert stored["status"] == "error"
    assert stored["content"] == "Hello World"
    assert "out of memory" in stored["error"]


def test_unexpected_error_mid_stream_is_reported(client, provider, app):
    provider.stream_error = RuntimeError("kaboom")
    cid = new_conversation(client)
    events = read_events(send(client, cid))
    assert events[-1]["type"] == "error"
    assert events[-1]["status"] == 500
    assert app.state.store.get_messages(cid)[-1]["status"] == "error"


def test_message_to_missing_conversation(client):
    assert send(client, 404).status_code == 404


def test_blank_message_rejected(client):
    cid = new_conversation(client)
    assert send(client, cid, content="   ").status_code == 422
    assert send(client, cid, content="").status_code == 422


def test_context_includes_system_prompt_history_and_window(client, provider):
    client.patch(
        "/api/settings",
        json={"system_prompt": "Be Socratic.", "context_max_messages": 3, "temperature": 0.4, "num_ctx": 4096},
    )
    cid = new_conversation(client)
    send(client, cid, content="one")
    send(client, cid, content="two")

    call = provider.calls[-1]
    # Window of 3 stored messages, plus the system prompt.
    assert call["messages"] == [
        ChatMessage("system", "Be Socratic."),
        ChatMessage("user", "one"),
        ChatMessage("assistant", "Hello World"),
        ChatMessage("user", "two"),
    ]

    send(client, cid, content="three")
    contents = [m.content for m in provider.calls[-1]["messages"]]
    assert contents == ["Be Socratic.", "two", "Hello World", "three"]
    assert call["options"] == GenerationOptions(temperature=0.4, num_ctx=4096, think=False)


def test_conversations_have_isolated_context(client, provider):
    first, second = new_conversation(client), new_conversation(client)
    send(client, first, content="about cats")
    send(client, second, content="about dogs")
    contents = [m.content for m in provider.calls[-1]["messages"] if m.role != "system"]
    assert contents == ["about dogs"]


def test_stateless_chat(client, provider, app):
    response = client.post(
        "/api/chat", json={"messages": [{"role": "user", "content": "hi"}], "model": "qwen3:8b"}
    )
    assert response.status_code == 200
    events = read_events(response)
    assert [e["type"] for e in events] == ["start", "delta", "delta", "done"]
    assert events[-1]["content"] == "Hello World"
    assert events[-1]["message"] is None
    assert app.state.store.stats()["messages"] == 0


def test_stateless_chat_invalid_model(client):
    response = client.post(
        "/api/chat", json={"model": "unknown", "messages": [{"role": "user", "content": "hi"}]}
    )
    assert response.status_code == 400
    assert "Model unknown not available" in response.json()["detail"]


# --- cancellation ----------------------------------------------------------------


@pytest.mark.anyio
async def test_cancellation_persists_partial_reply_and_closes_upstream(tmp_path):
    store = Mnemosyne(tmp_path / "logos.db")
    conversation = store.create_conversation()
    assistant = store.add_message(conversation["id"], "assistant", "", status="streaming")
    provider = FakeProvider(chunks=["Partial", " answer", " never sent"])

    stream = stream_reply(
        provider,
        "m",
        [ChatMessage("user", "hi")],
        GenerationOptions(),
        {"type": "start"},
        lambda **fields: store.update_message(assistant["id"], **fields),
    )
    received = [await stream.__anext__() for _ in range(3)]  # start + 2 deltas
    assert len(received) == 3
    await stream.aclose()  # what Starlette does when the client disconnects

    stored = store.get_message(assistant["id"])
    assert stored["status"] == "cancelled"
    assert stored["content"] == "Partial answer"
    assert provider.closed == 1


def test_streaming_replies_from_a_crashed_run_are_marked_interrupted(config):
    first = create_app(config, ProviderRegistry([FakeProvider()]))
    conversation = first.state.store.create_conversation()
    first.state.store.add_message(conversation["id"], "assistant", "half", status="streaming")

    second = create_app(config, ProviderRegistry([FakeProvider()]))
    assert second.state.store.get_messages(conversation["id"])[0]["status"] == "interrupted"
