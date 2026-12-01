"""V2 foundations: schema v2 migration, append-only audit log, cross-origin protection."""

import sqlite3

import pytest

from backend.mnemosyne import Mnemosyne
from backend.mnemosyne.store import SCHEMA_V1


def make_v1_database(path):
    """A database exactly as V1 left it, with data in it."""
    conn = sqlite3.connect(path)
    conn.executescript(SCHEMA_V1)
    conn.execute(
        "INSERT INTO conversations (id, title, activity, created_at, updated_at) VALUES (7, 'Old', 1, 't', 't')"
    )
    conn.executemany(
        "INSERT INTO messages (id, conversation_id, role, content, status, created_at) VALUES (?, 7, ?, ?, ?, 't')",
        [(41, "user", "hello", "complete"), (42, "assistant", "hi there", "cancelled")],
    )
    conn.execute("INSERT INTO settings (key, value) VALUES ('context_max_messages', '12')")
    conn.execute("PRAGMA user_version = 1")
    conn.commit()
    conn.close()


def test_fresh_database_is_current(tmp_path):
    store = Mnemosyne(tmp_path / "logos.db")
    assert store.stats()["schema_version"] == 3  # current schema


def test_v1_database_is_migrated_without_losing_data(tmp_path):
    path = tmp_path / "logos.db"
    make_v1_database(path)

    store = Mnemosyne(path)
    assert store.stats()["schema_version"] == 3  # migrated through v2 to the current schema
    assert store.get_conversation(7)["title"] == "Old"
    messages = store.get_messages(7)
    assert [(m["id"], m["role"], m["content"], m["status"]) for m in messages] == [
        (41, "user", "hello", "complete"),
        (42, "assistant", "hi there", "cancelled"),
    ]
    assert messages[0]["tool_calls"] is None
    assert store.get_settings() == {"context_max_messages": 12}

    # New rows continue the id sequence, and tool messages are now allowed.
    tool = store.add_message(7, "tool", "result", tool_name="list_directory", tool_call_id="call_1")
    assert tool["id"] > 42
    assert (tool["role"], tool["tool_name"], tool["tool_call_id"]) == ("tool", "list_directory", "call_1")

    # Foreign-key cascade still works on the rebuilt table.
    assert store.delete_conversation(7) is True
    assert store.stats()["messages"] == 0


def test_migration_keeps_a_backup_of_the_v1_database(tmp_path):
    path = tmp_path / "logos.db"
    make_v1_database(path)
    Mnemosyne(path)
    backup = tmp_path / "logos.v1-backup.db"
    assert backup.exists()
    conn = sqlite3.connect(backup)
    assert conn.execute("PRAGMA user_version").fetchone()[0] == 1
    assert conn.execute("SELECT COUNT(*) FROM messages").fetchone()[0] == 2
    conn.close()


def test_migration_is_idempotent(tmp_path):
    path = tmp_path / "logos.db"
    make_v1_database(path)
    Mnemosyne(path)
    store = Mnemosyne(path)  # reopening must not migrate again or duplicate anything
    assert store.stats()["schema_version"] == 3
    assert store.stats()["messages"] == 2


def test_assistant_tool_calls_round_trip(tmp_path):
    store = Mnemosyne(tmp_path / "logos.db")
    conv = store.create_conversation()
    calls = [{"id": "call_1", "name": "list_directory", "arguments": {"path": "C:/Notes"}}]
    msg = store.add_message(conv["id"], "assistant", "", tool_calls=calls)
    assert store.get_message(msg["id"])["tool_calls"] == calls
    updated = store.update_message(msg["id"], tool_calls=calls + [{"id": "c2", "name": "x", "arguments": {}}])
    assert len(updated["tool_calls"]) == 2


# --- audit log -----------------------------------------------------------------------


def test_audit_log_appends_and_lists_newest_first(tmp_path):
    store = Mnemosyne(tmp_path / "logos.db")
    first = store.append_audit(tool="current_time", arguments={}, decision="allowed", decided_by="policy", status="ok")
    second = store.append_audit(
        tool="read_file",
        arguments={"path": "C:/Notes/a.md"},
        decision="denied",
        decided_by="user",
        status="skipped",
        conversation_id=3,
        risk="read",
    )
    entries = store.list_audit()
    assert [e["id"] for e in entries] == [second["id"], first["id"]]
    assert entries[0]["arguments"] == {"path": "C:/Notes/a.md"}
    assert entries[0]["conversation_id"] == 3
    assert store.list_audit(before_id=second["id"])[0]["id"] == first["id"]


def test_audit_log_cannot_be_altered_or_deleted(tmp_path):
    store = Mnemosyne(tmp_path / "logos.db")
    entry = store.append_audit(tool="t", arguments={}, decision="allowed", decided_by="policy", status="ok")
    conn = sqlite3.connect(store.path)
    with pytest.raises(sqlite3.DatabaseError, match="append-only"):
        conn.execute("UPDATE audit_log SET status = 'error' WHERE id = ?", (entry["id"],))
    with pytest.raises(sqlite3.DatabaseError, match="append-only"):
        conn.execute("DELETE FROM audit_log WHERE id = ?", (entry["id"],))
    conn.close()


def test_audit_log_survives_conversation_deletion(tmp_path):
    store = Mnemosyne(tmp_path / "logos.db")
    conv = store.create_conversation()
    store.append_audit(tool="t", arguments={}, decision="allowed", decided_by="policy", status="ok", conversation_id=conv["id"])
    store.delete_conversation(conv["id"])
    assert len(store.list_audit()) == 1


# --- cross-origin protection ---------------------------------------------------------


def test_state_changing_request_from_another_site_is_blocked(client):
    response = client.post("/api/conversations", headers={"Origin": "https://evil.example.com"})
    assert response.status_code == 403
    assert response.json() == {"detail": "Cross-origin request blocked", "status": 403}


def test_cross_site_fetch_without_origin_is_blocked(client):
    response = client.delete("/api/conversations/1", headers={"Sec-Fetch-Site": "cross-site"})
    assert response.status_code == 403


@pytest.mark.parametrize("origin", ["http://127.0.0.1:8000", "http://localhost:8000", "http://127.0.0.1:5173"])
def test_own_origins_are_allowed(client, origin):
    response = client.post("/api/conversations", headers={"Origin": origin, "Sec-Fetch-Site": "same-origin"})
    assert response.status_code == 201


def test_other_local_port_is_blocked(client):
    response = client.post("/api/conversations", headers={"Origin": "http://127.0.0.1:3000"})
    assert response.status_code == 403


def test_reads_are_not_affected(client):
    response = client.get("/api/health", headers={"Origin": "https://evil.example.com"})
    assert response.status_code == 200
