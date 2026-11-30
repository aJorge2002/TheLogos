"""SQLite-backed conversation and settings store.

Design notes:
- Every statement uses bound parameters; no user input is ever interpolated into SQL.
- A short-lived connection is opened per operation. SQLite connections are cheap,
  and this keeps the store safe to call from FastAPI's thread pool and event loop.
- Schema evolution is tracked with ``PRAGMA user_version``.
"""

from __future__ import annotations

import json
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator

SCHEMA_VERSION = 1
DEFAULT_TITLE = "New conversation"
MAX_TITLE_LENGTH = 200

ROLES = ("system", "user", "assistant")
STATUSES = ("complete", "streaming", "cancelled", "error", "interrupted")

_SCHEMA_V1 = """
CREATE TABLE IF NOT EXISTS conversations (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    title       TEXT NOT NULL,
    provider    TEXT,
    model       TEXT,
    activity    INTEGER NOT NULL DEFAULT 0,  -- monotonic recency order
    created_at  TEXT NOT NULL,
    updated_at  TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_conversations_activity ON conversations(activity DESC);

CREATE TABLE IF NOT EXISTS messages (
    id               INTEGER PRIMARY KEY AUTOINCREMENT,
    conversation_id  INTEGER NOT NULL
                     REFERENCES conversations(id) ON DELETE CASCADE,
    role             TEXT NOT NULL CHECK (role IN ('system', 'user', 'assistant')),
    content          TEXT NOT NULL DEFAULT '',
    thinking         TEXT,
    status           TEXT NOT NULL DEFAULT 'complete'
                     CHECK (status IN ('complete', 'streaming', 'cancelled', 'error', 'interrupted')),
    provider         TEXT,
    model            TEXT,
    error            TEXT,
    created_at       TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_messages_conversation ON messages(conversation_id, id);

CREATE TABLE IF NOT EXISTS settings (
    key    TEXT PRIMARY KEY,
    value  TEXT NOT NULL
);
"""


def utcnow() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="microseconds").replace("+00:00", "Z")


def _clean_title(title: str | None) -> str:
    cleaned = " ".join(str(title or "").split())[:MAX_TITLE_LENGTH]
    return cleaned or DEFAULT_TITLE


# Constant SQL fragment (no user input): next value of the recency sequence.
_NEXT_ACTIVITY = "SELECT COALESCE(MAX(activity), 0) + 1 FROM conversations"

_CONVERSATION_COLUMNS = """
    c.id, c.title, c.provider, c.model, c.created_at, c.updated_at,
    (SELECT COUNT(*) FROM messages m WHERE m.conversation_id = c.id) AS message_count
"""


class Mnemosyne:
    """Persistent conversation memory."""

    def __init__(self, path: Path | str) -> None:
        self.path = Path(path).expanduser().resolve()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._migrate()

    # --- infrastructure -------------------------------------------------

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(self.path, timeout=10)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        try:
            with conn:  # commits on success, rolls back on exception
                yield conn
        finally:
            conn.close()

    def _migrate(self) -> None:
        with self._connect() as conn:
            conn.execute("PRAGMA journal_mode = WAL")
            version = conn.execute("PRAGMA user_version").fetchone()[0]
            if version < 1:
                conn.executescript(_SCHEMA_V1)
                conn.execute(f"PRAGMA user_version = {SCHEMA_VERSION:d}")

    # --- conversations --------------------------------------------------

    def create_conversation(
        self, title: str | None = None, provider: str | None = None, model: str | None = None
    ) -> dict[str, Any]:
        now = utcnow()
        with self._connect() as conn:
            cursor = conn.execute(
                "INSERT INTO conversations (title, provider, model, activity, created_at, updated_at) "
                f"VALUES (?, ?, ?, ({_NEXT_ACTIVITY}), ?, ?)",
                (_clean_title(title), provider, model, now, now),
            )
            conversation_id = cursor.lastrowid
        return self.get_conversation(conversation_id)  # type: ignore[return-value]

    def list_conversations(self) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                f"SELECT {_CONVERSATION_COLUMNS} FROM conversations c "
                "ORDER BY c.activity DESC, c.id DESC"
            ).fetchall()
        return [dict(row) for row in rows]

    def get_conversation(self, conversation_id: int) -> dict[str, Any] | None:
        with self._connect() as conn:
            row = conn.execute(
                f"SELECT {_CONVERSATION_COLUMNS} FROM conversations c WHERE c.id = ?",
                (conversation_id,),
            ).fetchone()
        return dict(row) if row else None

    def rename_conversation(self, conversation_id: int, title: str) -> dict[str, Any] | None:
        with self._connect() as conn:
            cursor = conn.execute(
                "UPDATE conversations SET title = ?, updated_at = ? WHERE id = ?",
                (_clean_title(title), utcnow(), conversation_id),
            )
        if cursor.rowcount == 0:
            return None
        return self.get_conversation(conversation_id)

    def touch_conversation(
        self, conversation_id: int, provider: str | None = None, model: str | None = None
    ) -> None:
        """Record the last-used provider/model and bump ``updated_at``."""
        with self._connect() as conn:
            conn.execute(
                "UPDATE conversations SET updated_at = ?, "
                f"activity = ({_NEXT_ACTIVITY}), "
                "provider = COALESCE(?, provider), model = COALESCE(?, model) WHERE id = ?",
                (utcnow(), provider, model, conversation_id),
            )

    def delete_conversation(self, conversation_id: int) -> bool:
        with self._connect() as conn:
            cursor = conn.execute("DELETE FROM conversations WHERE id = ?", (conversation_id,))
        return cursor.rowcount > 0

    # --- messages -------------------------------------------------------

    def add_message(
        self,
        conversation_id: int,
        role: str,
        content: str,
        *,
        status: str = "complete",
        provider: str | None = None,
        model: str | None = None,
    ) -> dict[str, Any]:
        if role not in ROLES:
            raise ValueError(f"Invalid role: {role!r}")
        if status not in STATUSES:
            raise ValueError(f"Invalid status: {status!r}")
        now = utcnow()
        with self._connect() as conn:
            exists = conn.execute(
                "SELECT 1 FROM conversations WHERE id = ?", (conversation_id,)
            ).fetchone()
            if not exists:
                raise LookupError(f"Conversation {conversation_id} not found")
            cursor = conn.execute(
                "INSERT INTO messages "
                "(conversation_id, role, content, status, provider, model, created_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?)",
                (conversation_id, role, str(content), status, provider, model, now),
            )
            conn.execute(
                f"UPDATE conversations SET updated_at = ?, activity = ({_NEXT_ACTIVITY}) WHERE id = ?",
                (now, conversation_id),
            )
            message_id = cursor.lastrowid
        return self.get_message(message_id)  # type: ignore[return-value]

    def get_message(self, message_id: int) -> dict[str, Any] | None:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM messages WHERE id = ?", (message_id,)).fetchone()
        return dict(row) if row else None

    def update_message(
        self,
        message_id: int,
        *,
        content: str | None = None,
        thinking: str | None = None,
        status: str | None = None,
        error: str | None = None,
    ) -> dict[str, Any] | None:
        if status is not None and status not in STATUSES:
            raise ValueError(f"Invalid status: {status!r}")
        with self._connect() as conn:
            conn.execute(
                "UPDATE messages SET content = COALESCE(?, content), "
                "thinking = COALESCE(?, thinking), status = COALESCE(?, status), "
                "error = COALESCE(?, error) WHERE id = ?",
                (content, thinking, status, error, message_id),
            )
        return self.get_message(message_id)

    def get_messages(self, conversation_id: int) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM messages WHERE conversation_id = ? ORDER BY id",
                (conversation_id,),
            ).fetchall()
        return [dict(row) for row in rows]

    def recover_interrupted(self) -> int:
        """Mark messages left 'streaming' by a previous process as 'interrupted'."""
        with self._connect() as conn:
            cursor = conn.execute(
                "UPDATE messages SET status = 'interrupted' WHERE status = 'streaming'"
            )
        return cursor.rowcount

    # --- settings -------------------------------------------------------

    def get_settings(self) -> dict[str, Any]:
        with self._connect() as conn:
            rows = conn.execute("SELECT key, value FROM settings").fetchall()
        return {row["key"]: json.loads(row["value"]) for row in rows}

    def save_settings(self, values: dict[str, Any]) -> None:
        with self._connect() as conn:
            conn.executemany(
                "INSERT INTO settings (key, value) VALUES (?, ?) "
                "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                [(key, json.dumps(value)) for key, value in values.items()],
            )

    # --- diagnostics ----------------------------------------------------

    def stats(self) -> dict[str, Any]:
        with self._connect() as conn:
            conversations = conn.execute("SELECT COUNT(*) FROM conversations").fetchone()[0]
            messages = conn.execute("SELECT COUNT(*) FROM messages").fetchone()[0]
            version = conn.execute("PRAGMA user_version").fetchone()[0]
        size = sum(
            p.stat().st_size
            for p in (self.path, Path(f"{self.path}-wal"))
            if p.exists()
        )
        return {
            "path": str(self.path),
            "size_bytes": size,
            "conversations": conversations,
            "messages": messages,
            "schema_version": version,
        }
