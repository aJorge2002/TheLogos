import os
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

DB_PATH = Path(
    os.environ.get(
        "THELOGOS_DB_PATH",
        os.path.join(Path(__file__).resolve().parent.parent, "test.db"),
    )
).expanduser().resolve()

ISO_UTC = "%Y-%m-%dT%H:%M:%SZ"


def utcnow() -> str:
    return datetime.now(timezone.utc).astimezone().strftime(ISO_UTC)


class Database:
    """Parameterized sqlite3 wrapper with conversation/message persistence."""

    SCHEMA = """
        CREATE TABLE IF NOT EXISTS conversations (
            id          INTEGER PRIMARY KEY AUTOINCREMENT,
            title       TEXT NOT NULL DEFAULT '' COLLATE NOCASE,
            created_at  TEXT NOT NULL,
            updated_at  TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS messages (
            id                 INTEGER PRIMARY KEY AUTOINCREMENT,
            conversation_id    INTEGER NOT NULL REFERENCES conversations(id)
                                 ON DELETE CASCADE,
            role               TEXT NOT NULL,
            content            TEXT NOT NULL DEFAULT '',
            created_at         TEXT NOT NULL
        );
    """

    def __init__(self, db_file: str = DB_PATH) -> None:
        self.db_file = db_file
        self.conn = sqlite3.connect(db_file, check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        self._init_schema()

    def _init_schema(self) -> None:
        with self.conn:
            self.conn.executescript(self.SCHEMA)

    def close(self) -> None:
        if self.conn is not None:
            self.conn.close()
            self.conn = None

    def __enter__(self) -> "Database":
        return self

    def __exit__(self, *exc_info) -> None:
        self.close()

    def query(self, table_name, columns="*", condition=None, order=None):
        """Return rows as a list of dicts, ordered deterministically."""
        if condition:
            sql = f"SELECT {columns} FROM {table_name} WHERE {condition}"
        else:
            sql = f"SELECT {columns} FROM {table_name}"
        if order:
            parts = [part.strip() for part in order.split(",")]
            sql += f" ORDER BY {', '.join(parts)}"
        return [dict(row) for row in self.conn.execute(sql).fetchall()]

    def insert(self, table_name, data) -> int:
        """Insert one row and return its integer key."""
        columns = ", ".join(data.keys())
        placeholders = ", ".join("?" for _ in data)
        fields = dict(enumerate(data.values()))
        with self.conn:
            cursor = self.conn.execute(
                f"INSERT INTO {table_name} ({columns}) VALUES ({placeholders})",
                tuple(data.values()),
            )
        return cursor.lastrowid

    # --- conversations -------------------------------------------------

    def create_conversation(self, title: str) -> int:
        title = str(title).strip()[:2000]
        now = utcnow()
        with self.conn:
            cursor = self.conn.execute(
                "INSERT INTO conversations (title, created_at, updated_at) "
                "VALUES (?, ?, ?)",
                (title, now, now),
            )
        return cursor.lastrowid

    def list_conversations(self) -> List[Dict[str, Any]]:
        return self.query("conversations", "*", "id ASC")

    def get_conversation(self, conversation_id: int) -> Optional[Dict[str, Any]]:
        rows = self.query("conversations", "*", f"id = ?", conversation_id)
        return rows[0] if rows else None

    def rename_conversation(self, conversation_id: int, title: str) -> None:
        title = str(title).strip()[:2000]
        now = utcnow()
        with self.conn:
            self.conn.execute(
                "UPDATE conversations SET title = ?, updated_at = ? "
                "WHERE id = ?",
                (title, now, conversation_id),
            )

    def delete_conversation(self, conversation_id: int) -> int:
        with self.conn:
            cursor = self.conn.execute(
                "DELETE FROM conversations WHERE id = ?",
                (conversation_id,),
            )
        return cursor.rowcount

    # --- messages ------------------------------------------------------

    def store_message(
        self, conversation_id: int, role: str, content: str
    ) -> int:
        now = utcnow()
        with self.conn:
            cursor = self.conn.execute(
                "INSERT INTO messages "
                "(conversation_id, role, content, created_at) "
                "VALUES (?, ?, ?, ?)",
                (conversation_id, role, str(content), now),
            )
        return cursor.lastrowid

    def get_conversation_messages(
        self, conversation_id: int
    ) -> List[Dict[str, Any]]:
        return self.query(
            "messages", "*", "conversation_id = ?", conversation_id,
            order="created_at, id",
        )