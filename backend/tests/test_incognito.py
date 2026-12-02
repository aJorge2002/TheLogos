"""Incognito chats: nothing is kept — no conversation, no uploads, no generated images.

The audit log still records that an action happened, without any of its content.
"""

import io
import json

from PIL import Image

from backend.app import create_app
from backend.nous import ProviderRegistry, ToolCall
from backend.tests.conftest import FakeProvider, read_events
from backend.tests.test_poiesis import FakeEngine


def png_bytes():
    buffer = io.BytesIO()
    Image.new("RGB", (40, 30), (20, 40, 80)).save(buffer, "PNG")
    return buffer.getvalue()


def start(client):
    response = client.post("/api/incognito")
    assert response.status_code == 201
    return response.json()


def test_an_incognito_chat_is_not_saved(client, app):
    session = start(client)
    events = read_events(client.post(f"/api/incognito/{session['id']}/messages", json={"content": "a secret"}))
    assert events[-1]["type"] == "done"
    assert events[-1]["message"]["content"] == "Hello World"
    assert client.get("/api/conversations").json() == []
    with app.state.store._connect() as conn:  # nothing reached the real database
        assert conn.execute("SELECT COUNT(*) FROM messages").fetchone()[0] == 0


def test_the_model_remembers_earlier_messages_within_the_chat(client, provider):
    session = start(client)
    read_events(client.post(f"/api/incognito/{session['id']}/messages", json={"content": "my name is Ada"}))
    read_events(client.post(f"/api/incognito/{session['id']}/messages", json={"content": "what is my name?"}))
    sent = [m.content for m in provider.calls[-1]["messages"]]
    assert "my name is Ada" in sent and "what is my name?" in sent


def test_ids_never_collide_with_saved_conversations(client):
    saved = client.post("/api/conversations").json()["id"]
    session = start(client)
    assert session["conversation"]["id"] >= 1_000_000_000 > saved


def test_uploads_and_generated_images_stay_out_of_the_library(client, app, provider):
    app.state.images = FakeEngine()
    session = start(client)
    sid = session["id"]
    upload = client.post(f"/api/incognito/{sid}/library", params={"name": "face.png"}, content=png_bytes(),
                         headers={"Content-Type": "application/octet-stream"})
    assert upload.status_code == 201
    item = upload.json()["item"]

    provider.script = [
        {"tool_calls": [ToolCall("c1", "generate_image", {"prompt": "a lighthouse", "reference_image": item["id"]})]},
        {"chunks": ["Done."]},
    ]
    events = read_events(client.post(f"/api/incognito/{sid}/messages", json={"content": "vary it", "attachments": [item["id"]]}))
    result = next(e for e in events if e["type"] == "tool_result")
    assert result["status"] == "ok"
    generated = result["message"]["attachments"][0]

    assert client.get("/api/library").json()["items"] == []
    assert list(app.state.library.folder.iterdir()) == []
    for library_id in (item["id"], generated["id"]):
        file = client.get(f"/api/incognito/{sid}/library/{library_id}/file")
        assert file.status_code == 200
        assert file.headers["cache-control"] == "no-store"  # the browser keeps no copy either


def test_the_audit_log_records_the_action_without_its_content(client, app, provider):
    app.state.images = FakeEngine()
    session = start(client)
    provider.script = [
        {"tool_calls": [ToolCall("c1", "generate_image", {"prompt": "a very private description"})]},
        {"chunks": ["Done."]},
    ]
    read_events(client.post(f"/api/incognito/{session['id']}/messages", json={"content": "make it"}))
    entry = app.state.store.list_audit()[0]
    assert (entry["tool"], entry["risk"], entry["decision"], entry["status"]) == ("generate_image", "create", "allowed", "ok")
    assert entry["conversation_id"] is None and entry["message_id"] is None
    assert entry["result_preview"] is None and entry["error"] is None
    assert "private" not in json.dumps(entry)
    assert entry["arguments"] == {"incognito": True}


def test_tools_that_save_files_to_your_folders_are_not_offered(client, tmp_path):
    assert client.patch("/api/permissions", json={"roots": [str(tmp_path)]}).status_code == 200
    cid = client.post("/api/conversations").json()["id"]
    normal = read_events(client.post(f"/api/conversations/{cid}/messages", json={"content": "hi"}))[0]["tools"]
    session = start(client)
    incognito = read_events(client.post(f"/api/incognito/{session['id']}/messages", json={"content": "hi"}))[0]["tools"]
    assert "write_file" in normal and "write_file" not in incognito
    assert "read_file" in incognito


def test_ending_deletes_everything(client, app):
    session = start(client)
    sid = session["id"]
    client.post(f"/api/incognito/{sid}/library", params={"name": "a.png"}, content=png_bytes(),
                headers={"Content-Type": "application/octet-stream"})
    folder = app.state.incognito.get(sid).folder
    assert folder.is_dir()
    assert client.delete(f"/api/incognito/{sid}").status_code == 204
    assert not folder.exists()
    assert client.post(f"/api/incognito/{sid}/messages", json={"content": "hi"}).status_code == 404
    assert client.delete(f"/api/incognito/{sid}").status_code == 204  # ending twice is harmless


def test_ending_by_beacon_when_the_window_closes(client, app):
    session = start(client)
    assert client.post(f"/api/incognito/{session['id']}/end").status_code == 204
    assert app.state.incognito.get(session["id"]) is None


def test_leftovers_from_a_crash_are_deleted_at_startup(config, tmp_path):
    leftover = config.data_dir / "incognito" / "old-session"
    leftover.mkdir(parents=True)
    (leftover / "logos.db").write_bytes(b"x")
    create_app(config, ProviderRegistry([FakeProvider()]))
    assert not leftover.exists()


def test_unknown_sessions_are_not_found(client):
    assert client.post("/api/incognito/nope/messages", json={"content": "hi"}).status_code == 404
    assert client.get("/api/incognito/nope/library/1/file").status_code == 404


def test_incognito_summary_stays_in_throwaway_store(client, app):
    session = start(client)
    held = app.state.incognito.get(session["id"])
    held.store.add_summary(session["conversation"]["id"], through_message_id=1, content="secret summary", folded_count=1, provider=None, model=None)
    assert held.store.latest_summary(session["conversation"]["id"])["content"] == "secret summary"
    with app.state.store._connect() as conn:  # nothing reached the real database
        assert conn.execute("SELECT COUNT(*) FROM context_summaries").fetchone()[0] == 0
