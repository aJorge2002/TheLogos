"""Conversation CRUD over HTTP, including persistence across restarts."""

from fastapi.testclient import TestClient

from backend.app import create_app
from backend.nous import ProviderRegistry
from backend.tests.conftest import FakeProvider


def test_create_and_list(client):
    created = client.post("/api/conversations", json={"title": "Stoicism"})
    assert created.status_code == 201
    assert created.json()["title"] == "Stoicism"

    untitled = client.post("/api/conversations")
    assert untitled.status_code == 201
    assert untitled.json()["title"] == "New conversation"

    listing = client.get("/api/conversations").json()
    assert [c["id"] for c in listing] == [untitled.json()["id"], created.json()["id"]]


def test_get_conversation_with_messages(client, app):
    conv = client.post("/api/conversations").json()
    app.state.store.add_message(conv["id"], "user", "hello")
    body = client.get(f"/api/conversations/{conv['id']}").json()
    assert body["message_count"] == 1
    assert body["messages"][0]["content"] == "hello"
    assert body["messages"][0]["status"] == "complete"


def test_get_missing_conversation(client):
    response = client.get("/api/conversations/999")
    assert response.status_code == 404
    assert response.json() == {"detail": "Conversation 999 not found", "status": 404}


def test_rename(client):
    conv = client.post("/api/conversations").json()
    response = client.patch(f"/api/conversations/{conv['id']}", json={"title": "Ethics"})
    assert response.status_code == 200
    assert response.json()["title"] == "Ethics"


def test_rename_validation(client):
    conv = client.post("/api/conversations").json()
    assert client.patch(f"/api/conversations/{conv['id']}", json={"title": "   "}).status_code == 422
    assert client.patch(f"/api/conversations/{conv['id']}", json={}).status_code == 422
    assert client.patch("/api/conversations/999", json={"title": "x"}).status_code == 404


def test_delete(client, app):
    conv = client.post("/api/conversations").json()
    app.state.store.add_message(conv["id"], "user", "bye")
    assert client.delete(f"/api/conversations/{conv['id']}").status_code == 204
    assert client.get(f"/api/conversations/{conv['id']}").status_code == 404
    assert client.delete(f"/api/conversations/{conv['id']}").status_code == 404


def test_conversations_survive_application_restart(config):
    registry = ProviderRegistry([FakeProvider()])
    with TestClient(create_app(config, registry), base_url="http://127.0.0.1") as first:
        conv = first.post("/api/conversations", json={"title": "Persistent"}).json()
        events = first.post(
            f"/api/conversations/{conv['id']}/messages", json={"content": "Remember me"}
        )
        assert events.status_code == 200

    with TestClient(create_app(config, registry), base_url="http://127.0.0.1") as second:
        listing = second.get("/api/conversations").json()
        assert [c["title"] for c in listing] == ["Persistent"]
        messages = second.get(f"/api/conversations/{conv['id']}").json()["messages"]
        assert [(m["role"], m["content"]) for m in messages] == [
            ("user", "Remember me"),
            ("assistant", "Hello World"),
        ]


def test_conversation_detail_includes_summaries(client, app):
    conv = client.post("/api/conversations").json()
    message = app.state.store.add_message(conv["id"], "user", "hello")
    app.state.store.add_summary(conv["id"], through_message_id=message["id"], content="Goal: hello", folded_count=1, provider="ollama", model="m")
    body = client.get(f"/api/conversations/{conv['id']}").json()
    assert body["summaries"][0]["through_message_id"] == message["id"]
    assert body["summaries"][0]["content"] == "Goal: hello"


def test_conversation_detail_without_summaries(client):
    conv = client.post("/api/conversations").json()
    assert client.get(f"/api/conversations/{conv['id']}").json()["summaries"] == []
