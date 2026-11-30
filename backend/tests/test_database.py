import os
import pytest

from backend.database import Database


@pytest.fixture
def db_file(tmp_path):
    return str(tmp_path / "theologos.db")


@pytest.fixture
def db(db_file):
    with Database(db_file) as database:
        yield database


def test_create_conversation(db):
    conversation_id = db.create_conversation("Alpha")
    assert isinstance(conversation_id, int)
    assert conversation_id > 0

    rows = db.list_conversations()
    assert len(rows) == 1
    assert rows[0]["id"] == conversation_id
    assert rows[0]["title"] == "Alpha"
    assert rows[0]["created_at"]


def test_unique_ids(db):
    ids = [db.create_conversation(f"Conv {i}") for i in range(5)]
    assert len(ids) == len(set(ids))

    messages = [db.store_message(ids[i], "user", f"Message {i}") for i in range(5)]
    assert len(messages) == len(set(messages))


def test_conversation_survives_reopen(db_file):
    first = Database(db_file)
    first.create_conversation("Persisted")
    for role, content in (("user", "one"), ("assistant", "two")):
        first.store_message(first.get_conversation(1)["id"], role, content)
    first.close()

    with Database(db_file) as second:
        rows = second.list_conversations()
        assert len(rows) == 1
        assert rows[0]["title"] == "Persisted"
        assert second.get_conversation(rows[0]["id"]) is not None
        msgs = second.get_conversation_messages(rows[0]["id"])
        assert len(msgs) == 2
        assert [m["role"] for m in msgs] == ["user", "assistant"]
    second.close()


def test_conversation_isolation(db):
    first_id = db.create_conversation("First")
    second_id = db.create_conversation("Second")

    db.store_message(first_id, "user", "hello")
    db.store_message(second_id, "user", "world")

    assert len(db.get_conversation_messages(first_id)) == 1
    assert len(db.get_conversation_messages(second_id)) == 1

    assert db.get_conversation(first_id)["title"] == "First"
    assert db.get_conversation(second_id)["title"] == "Second"


def test_rename_conversation(db):
    conversation_id = db.create_conversation("Original")
    db.rename_conversation(conversation_id, "Renamed")

    rows = db.list_conversations()
    assert rows[0]["title"] == "Renamed"
    assert rows[0]["updated_at"]


def test_delete_conversation(db):
    first_id = db.create_conversation("To delete")
    db.store_message(first_id, "user", "payload")
    assert db.delete_conversation(first_id) == 1

    assert db.get_conversation(first_id) is None
    assert db.get_conversation_messages(first_id) == []
    assert len(db.list_conversations()) == 0


def test_invalid_conversation_id(db):
    assert db.get_conversation(999999999) is None
    assert db.get_conversation_messages(999999999) == []


def test_sql_injection(db):
    evil = "'; DROP TABLE conversations; --"
    db.create_conversation(evil)
    db.store_message(db.get_conversation(1)["id"], "user", evil)
    db.rename_conversation(db.get_conversation(1)["id"], evil)

    assert len(db.list_conversations()) == 1
    assert db.get_conversation(1)["title"] == evil
    assert db.get_conversation_messages(1)[0]["content"] == evil


def test_message_ordering(db):
    conversation_id = db.create_conversation("Ordered")
    for i in (3, 1, 2):
        db.store_message(conversation_id, "user", f"Message {i}")

    rows = db.get_conversation_messages(conversation_id)
    assert [row["id"] for row in rows] == [1, 2, 3]
    assert [row["content"] for row in rows] == ["Message 1", "Message 2", "Message 3"]


def test_insert_returns_integer_key(db):
    data = {"title": "Via insert", "created_at": "T", "updated_at": "T"}
    assert isinstance(db.insert("conversations", data), int)
    assert db.get_conversation(data["title"]) is not None