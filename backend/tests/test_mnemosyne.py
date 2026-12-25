"""Mnemosyne: SQLite conversation memory."""

import sqlite3

import pytest

from backend.mnemosyne import Mnemosyne
from backend.mnemosyne.store import SCHEMA_VERSION


@pytest.fixture
def db_path(tmp_path):
    return tmp_path / "nested" / "logos.db"


@pytest.fixture
def store(db_path):
    return Mnemosyne(db_path)


def test_creates_database_and_parent_directory(db_path, store):
    assert db_path.exists()
    assert store.stats()["schema_version"] >= 1


def test_create_conversation_defaults(store):
    conv = store.create_conversation()
    assert isinstance(conv["id"], int)
    assert conv["title"] == "New conversation"
    assert conv["created_at"] and conv["updated_at"]
    assert conv["message_count"] == 0


def test_create_conversation_with_title_and_model(store):
    conv = store.create_conversation("  Alpha  ", provider="ollama", model="qwen3:8b")
    assert conv["title"] == "Alpha"
    assert conv["provider"] == "ollama"
    assert conv["model"] == "qwen3:8b"


def test_title_is_truncated(store):
    conv = store.create_conversation("x" * 500)
    assert len(conv["title"]) == 200


def test_list_conversations_most_recent_first(store):
    first = store.create_conversation("First")
    second = store.create_conversation("Second")
    store.add_message(first["id"], "user", "bump")
    ids = [c["id"] for c in store.list_conversations()]
    assert ids == [first["id"], second["id"]]
    assert store.list_conversations()[0]["message_count"] == 1


def test_get_missing_conversation_returns_none(store):
    assert store.get_conversation(999_999) is None
    assert store.get_messages(999_999) == []


def test_rename_conversation(store):
    conv = store.create_conversation("Original")
    renamed = store.rename_conversation(conv["id"], "Renamed")
    assert renamed["title"] == "Renamed"
    assert store.get_conversation(conv["id"])["title"] == "Renamed"


def test_rename_missing_conversation_returns_none(store):
    assert store.rename_conversation(12345, "x") is None


def test_delete_conversation_cascades_messages(store):
    conv = store.create_conversation("To delete")
    store.add_message(conv["id"], "user", "payload")
    assert store.delete_conversation(conv["id"]) is True
    assert store.get_conversation(conv["id"]) is None
    assert store.get_messages(conv["id"]) == []
    assert store.stats()["messages"] == 0


def test_delete_missing_conversation_returns_false(store):
    assert store.delete_conversation(4242) is False


def test_messages_are_ordered_and_isolated(store):
    a = store.create_conversation("A")
    b = store.create_conversation("B")
    for i in (3, 1, 2):
        store.add_message(a["id"], "user", f"a{i}")
    store.add_message(b["id"], "user", "b")
    assert [m["content"] for m in store.get_messages(a["id"])] == ["a3", "a1", "a2"]
    assert [m["content"] for m in store.get_messages(b["id"])] == ["b"]


def test_add_message_rejects_unknown_conversation(store):
    with pytest.raises(LookupError):
        store.add_message(777, "user", "orphan")


def test_add_message_rejects_invalid_role(store):
    conv = store.create_conversation()
    with pytest.raises(ValueError):
        store.add_message(conv["id"], "root", "nope")


def test_update_message(store):
    conv = store.create_conversation()
    msg = store.add_message(conv["id"], "assistant", "", status="streaming", model="m")
    updated = store.update_message(msg["id"], content="done", thinking="hmm", status="complete")
    assert updated["content"] == "done"
    assert updated["thinking"] == "hmm"
    assert updated["status"] == "complete"
    assert updated["model"] == "m"


def test_update_message_rejects_invalid_status(store):
    conv = store.create_conversation()
    msg = store.add_message(conv["id"], "assistant", "")
    with pytest.raises(ValueError):
        store.update_message(msg["id"], status="bogus")


def test_persists_across_reopen(db_path):
    first = Mnemosyne(db_path)
    conv = first.create_conversation("Persisted")
    first.add_message(conv["id"], "user", "one")
    first.add_message(conv["id"], "assistant", "two")

    second = Mnemosyne(db_path)
    rows = second.list_conversations()
    assert [r["title"] for r in rows] == ["Persisted"]
    assert [m["role"] for m in second.get_messages(conv["id"])] == ["user", "assistant"]


def test_recover_interrupted_marks_streaming_messages(db_path):
    first = Mnemosyne(db_path)
    conv = first.create_conversation()
    msg = first.add_message(conv["id"], "assistant", "partial", status="streaming")

    second = Mnemosyne(db_path)
    assert second.recover_interrupted() == 1
    assert second.get_messages(conv["id"])[0]["status"] == "interrupted"
    assert second.get_messages(conv["id"])[0]["id"] == msg["id"]


def test_sql_injection_is_stored_literally(store):
    evil = "'; DROP TABLE conversations; --"
    conv = store.create_conversation(evil)
    store.add_message(conv["id"], "user", evil)
    store.rename_conversation(conv["id"], evil)
    assert store.get_conversation(conv["id"])["title"] == evil
    assert store.get_messages(conv["id"])[0]["content"] == evil
    assert len(store.list_conversations()) == 1


def test_settings_roundtrip(store):
    assert store.get_settings() == {}
    store.save_settings({"system_prompt": "Be wise.", "context_max_messages": 10})
    store.save_settings({"context_max_messages": 12})
    assert store.get_settings() == {"system_prompt": "Be wise.", "context_max_messages": 12}


def test_stats(store, db_path):
    conv = store.create_conversation()
    store.add_message(conv["id"], "user", "hello")
    stats = store.stats()
    assert stats["path"] == str(db_path)
    assert stats["conversations"] == 1
    assert stats["messages"] == 1
    assert stats["size_bytes"] > 0


def test_foreign_keys_enforced_at_sql_level(db_path, store):
    conn = sqlite3.connect(db_path)
    conn.execute("PRAGMA foreign_keys = ON")
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute(
            "INSERT INTO messages (conversation_id, role, content, status, created_at) "
            "VALUES (?, ?, ?, ?, ?)",
            (999, "user", "x", "complete", "t"),
        )
    conn.close()


# --- context summaries (v10) -------------------------------------------------------------------


def test_summaries_roundtrip_and_latest(store):
    conv = store.create_conversation()
    assert store.latest_summary(conv["id"]) is None
    first = store.add_summary(conv["id"], through_message_id=4, content="one", folded_count=4, provider="ollama", model="m")
    second = store.add_summary(conv["id"], through_message_id=9, content="two", folded_count=5, provider="ollama", model="m")
    assert first["content"] == "one" and first["conversation_id"] == conv["id"] and first["created_at"]
    assert store.latest_summary(conv["id"]) == second
    assert [s["through_message_id"] for s in store.list_summaries(conv["id"])] == [4, 9]


def test_summaries_cascade_with_conversation(store):
    conv = store.create_conversation()
    store.add_summary(conv["id"], through_message_id=1, content="s", folded_count=1, provider=None, model=None)
    store.delete_conversation(conv["id"])
    assert store.list_summaries(conv["id"]) == []


def test_migration_v9_to_v10(db_path):
    Mnemosyne(db_path)
    conn = sqlite3.connect(db_path)
    conn.execute("DROP TABLE context_summaries")
    conn.execute("ALTER TABLE messages DROP COLUMN stats")
    conn.execute("ALTER TABLE conversations DROP COLUMN origin")
    conn.execute("PRAGMA user_version = 9")
    conn.commit()
    conn.close()
    store = Mnemosyne(db_path)
    assert store.stats()["schema_version"] == SCHEMA_VERSION
    conv = store.create_conversation()
    assert store.add_summary(conv["id"], through_message_id=1, content="s", folded_count=1, provider=None, model=None)
