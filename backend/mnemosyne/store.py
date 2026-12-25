"""SQLite-backed conversation and settings store.

Design notes:
- Every statement uses bound parameters; no user input is ever interpolated into SQL.
- A short-lived connection is opened per operation. SQLite connections are cheap,
  and this keeps the store safe to call from FastAPI's thread pool and event loop.
- Schema evolution is tracked with ``PRAGMA user_version``; each migration runs once,
  in order, inside a transaction. An existing database is backed up before migrating.
- The audit log is append-only, enforced by triggers in the database itself.
"""

from __future__ import annotations

import json
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator

SCHEMA_VERSION = 11
DEFAULT_TITLE = "New conversation"
MAX_TITLE_LENGTH = 200

ROLES = ("system", "user", "assistant", "tool")
STATUSES = ("complete", "streaming", "cancelled", "error", "interrupted")
ORIGINS = ("chat", "department")

# The V1 schema, kept verbatim: new databases are created at V1 and migrated forward,
# so the migration path is exercised on every fresh install.
SCHEMA_V1 = """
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

# V2: tool messages (role 'tool', tool_calls on assistant messages) and the audit log.
# SQLite cannot alter a CHECK constraint, so `messages` is rebuilt with ids preserved.
_MIGRATE_V2 = """
BEGIN;
CREATE TABLE messages_v2 (
    id               INTEGER PRIMARY KEY AUTOINCREMENT,
    conversation_id  INTEGER NOT NULL
                     REFERENCES conversations(id) ON DELETE CASCADE,
    role             TEXT NOT NULL CHECK (role IN ('system', 'user', 'assistant', 'tool')),
    content          TEXT NOT NULL DEFAULT '',
    thinking         TEXT,
    status           TEXT NOT NULL DEFAULT 'complete'
                     CHECK (status IN ('complete', 'streaming', 'cancelled', 'error', 'interrupted')),
    provider         TEXT,
    model            TEXT,
    error            TEXT,
    tool_calls       TEXT,   -- JSON list on assistant messages that requested tools
    tool_call_id     TEXT,   -- on tool messages: the call this result answers
    tool_name        TEXT,   -- on tool messages: the tool that produced it
    created_at       TEXT NOT NULL
);
INSERT INTO messages_v2 (id, conversation_id, role, content, thinking, status, provider, model, error, created_at)
    SELECT id, conversation_id, role, content, thinking, status, provider, model, error, created_at FROM messages;
DROP TABLE messages;
ALTER TABLE messages_v2 RENAME TO messages;
CREATE INDEX idx_messages_conversation ON messages(conversation_id, id);

CREATE TABLE audit_log (
    id               INTEGER PRIMARY KEY AUTOINCREMENT,
    created_at       TEXT NOT NULL,
    conversation_id  INTEGER,          -- no foreign key: the record outlives the conversation
    message_id       INTEGER,
    tool             TEXT NOT NULL,
    risk             TEXT,
    arguments        TEXT NOT NULL,    -- JSON
    decision         TEXT NOT NULL,    -- allowed | approved | denied | blocked
    decided_by       TEXT NOT NULL,    -- policy | user | timeout | cancelled
    status           TEXT NOT NULL,    -- ok | error | skipped
    result_preview   TEXT,
    result_size      INTEGER,
    error            TEXT,
    duration_ms      INTEGER
);
CREATE INDEX idx_audit_conversation ON audit_log(conversation_id, id);
CREATE TRIGGER audit_log_no_update BEFORE UPDATE ON audit_log
BEGIN SELECT RAISE(ABORT, 'audit log is append-only'); END;
CREATE TRIGGER audit_log_no_delete BEFORE DELETE ON audit_log
BEGIN SELECT RAISE(ABORT, 'audit log is append-only'); END;

PRAGMA user_version = 2;
COMMIT;
"""

# V3: the Library of Alexandria — the catalogue of uploaded files (stored in data/library).
_MIGRATE_V3 = """
BEGIN;
CREATE TABLE library_items (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    name         TEXT NOT NULL,          -- the original file name
    stored_name  TEXT NOT NULL UNIQUE,   -- the file in data/library
    kind         TEXT NOT NULL CHECK (kind IN ('dataset', 'document')),
    format       TEXT NOT NULL,
    size_bytes   INTEGER NOT NULL,
    sha256       TEXT NOT NULL UNIQUE,   -- identical uploads are stored once
    profile      TEXT NOT NULL,          -- JSON: columns, rows, preview…
    created_at   TEXT NOT NULL
);
PRAGMA user_version = 3;
COMMIT;
"""

# V4: images and fonts in the library, items created by The Logos (origin + meta), and
# attachments on messages (reference images, files, generated images).
_MIGRATE_V4 = """
BEGIN;
CREATE TABLE library_items_v4 (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    name         TEXT NOT NULL,
    stored_name  TEXT NOT NULL UNIQUE,
    kind         TEXT NOT NULL CHECK (kind IN ('dataset', 'document', 'image', 'font')),
    format       TEXT NOT NULL,
    size_bytes   INTEGER NOT NULL,
    sha256       TEXT NOT NULL UNIQUE,
    profile      TEXT NOT NULL,
    origin       TEXT NOT NULL DEFAULT 'upload' CHECK (origin IN ('upload', 'generated')),
    meta         TEXT,                   -- JSON: how a generated item was made (tool, prompt…)
    created_at   TEXT NOT NULL
);
INSERT INTO library_items_v4 (id, name, stored_name, kind, format, size_bytes, sha256, profile, created_at)
    SELECT id, name, stored_name, kind, format, size_bytes, sha256, profile, created_at FROM library_items;
DROP TABLE library_items;
ALTER TABLE library_items_v4 RENAME TO library_items;
ALTER TABLE messages ADD COLUMN attachments TEXT;   -- JSON list of {id, name, kind, format}
PRAGMA user_version = 4;
COMMIT;
"""

# V5: knowledge (indexed Library documents and vault notes: passages, embeddings, full-text
# index), approved memories, and the sources a reply cited.
_MIGRATE_V5 = """
BEGIN;
CREATE TABLE knowledge_sources (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    kind        TEXT NOT NULL CHECK (kind IN ('library', 'vault')),
    vault       TEXT NOT NULL DEFAULT '',    -- vault name ('' for the Library)
    ref         TEXT NOT NULL,               -- library item id, or the note's path in the vault
    title       TEXT NOT NULL,
    path        TEXT NOT NULL,
    sha256      TEXT NOT NULL,
    model       TEXT NOT NULL,               -- embedding model used
    indexed_at  TEXT NOT NULL,
    UNIQUE (kind, vault, ref)
);
CREATE TABLE knowledge_chunks (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    source_id   INTEGER NOT NULL REFERENCES knowledge_sources(id) ON DELETE CASCADE,
    ordinal     INTEGER NOT NULL,
    heading     TEXT NOT NULL DEFAULT '',
    text        TEXT NOT NULL,
    embedding   BLOB NOT NULL                -- float32, normalised
);
CREATE INDEX idx_knowledge_chunks_source ON knowledge_chunks(source_id);
CREATE VIRTUAL TABLE knowledge_fts USING fts5(
    text, heading, content='knowledge_chunks', content_rowid='id', tokenize='porter unicode61'
);
CREATE TRIGGER knowledge_chunks_ai AFTER INSERT ON knowledge_chunks BEGIN
    INSERT INTO knowledge_fts (rowid, text, heading) VALUES (new.id, new.text, new.heading);
END;
CREATE TRIGGER knowledge_chunks_ad AFTER DELETE ON knowledge_chunks BEGIN
    INSERT INTO knowledge_fts (knowledge_fts, rowid, text, heading) VALUES ('delete', old.id, old.text, old.heading);
END;
CREATE TABLE memories (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    text        TEXT NOT NULL,
    origin      TEXT NOT NULL CHECK (origin IN ('user', 'model')),
    created_at  TEXT NOT NULL,
    updated_at  TEXT NOT NULL
);
ALTER TABLE messages ADD COLUMN citations TEXT;    -- JSON list of cited passages
PRAGMA user_version = 5;
COMMIT;
"""

# V6: plans — multi-step work the user approved, run step by step (resumable), optionally on a
# schedule. Each plan works in its own conversation, so every step is visible in the history.
_MIGRATE_V6 = """
BEGIN;
CREATE TABLE plans (
    id                      INTEGER PRIMARY KEY AUTOINCREMENT,
    title                   TEXT NOT NULL,
    goal                    TEXT NOT NULL,
    status                  TEXT NOT NULL CHECK (status IN
        ('proposed', 'approved', 'running', 'waiting', 'paused', 'done', 'failed', 'cancelled', 'rejected')),
    schedule                TEXT,              -- JSON (see backend/praxis/planner.py), NULL = run once
    next_run_at             TEXT,              -- UTC ISO time the next run is due
    runs                    INTEGER NOT NULL DEFAULT 0,
    last_run_at             TEXT,
    origin_conversation_id  INTEGER REFERENCES conversations(id) ON DELETE SET NULL,
    conversation_id         INTEGER REFERENCES conversations(id) ON DELETE SET NULL,
    provider                TEXT,
    model                   TEXT,
    error                   TEXT,
    created_at              TEXT NOT NULL,
    updated_at              TEXT NOT NULL
);
CREATE TABLE plan_steps (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    plan_id      INTEGER NOT NULL REFERENCES plans(id) ON DELETE CASCADE,
    ordinal      INTEGER NOT NULL,
    title        TEXT NOT NULL,
    instruction  TEXT NOT NULL,
    status       TEXT NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'running', 'done', 'failed', 'skipped')),
    result       TEXT,
    error        TEXT,
    started_at   TEXT,
    finished_at  TEXT
);
CREATE INDEX idx_plan_steps_plan ON plan_steps(plan_id, ordinal);
PRAGMA user_version = 6;
COMMIT;
"""

# V7: Agora (business) — prospects and customers, their activity log, and a kind on plans (e.g.
# the daily briefing).
_MIGRATE_V7 = """
BEGIN;
CREATE TABLE prospects (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    name          TEXT NOT NULL,
    category      TEXT NOT NULL DEFAULT '',
    location      TEXT NOT NULL DEFAULT '',     -- address or town
    contact       TEXT NOT NULL DEFAULT '',     -- the person to talk to
    email         TEXT NOT NULL DEFAULT '',
    phone         TEXT NOT NULL DEFAULT '',
    website       TEXT NOT NULL DEFAULT '',     -- empty: no website (the opportunity)
    stage         TEXT NOT NULL DEFAULT 'found'
                  CHECK (stage IN ('found', 'site_built', 'contacted', 'replied', 'won', 'lost')),
    next_action   TEXT NOT NULL DEFAULT '',
    follow_up_on  TEXT,                          -- YYYY-MM-DD
    notes         TEXT NOT NULL DEFAULT '',
    source        TEXT NOT NULL DEFAULT 'manual',
    created_at    TEXT NOT NULL,
    updated_at    TEXT NOT NULL
);
CREATE INDEX idx_prospects_stage ON prospects(stage);
CREATE INDEX idx_prospects_follow_up ON prospects(follow_up_on);
CREATE TABLE prospect_events (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    prospect_id  INTEGER NOT NULL REFERENCES prospects(id) ON DELETE CASCADE,
    kind         TEXT NOT NULL CHECK (kind IN ('created', 'stage', 'update', 'note', 'import')),
    text         TEXT NOT NULL,
    origin       TEXT NOT NULL CHECK (origin IN ('user', 'agent')),
    created_at   TEXT NOT NULL
);
CREATE INDEX idx_prospect_events ON prospect_events(prospect_id, id);
ALTER TABLE plans ADD COLUMN kind TEXT;          -- e.g. 'briefing'
PRAGMA user_version = 7;
COMMIT;
"""

# V8: Agora as a company — departments work through work orders and hand them to each other;
# Web Studio's sites and Outreach's email drafts.
_MIGRATE_V8 = """
BEGIN;
CREATE TABLE work_orders (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    department   TEXT NOT NULL CHECK (department IN ('director', 'sales', 'web_studio', 'outreach')),
    kind         TEXT NOT NULL,
    prospect_id  INTEGER REFERENCES prospects(id) ON DELETE CASCADE,
    input        TEXT NOT NULL DEFAULT '{}',   -- JSON (the handoff payload)
    status       TEXT NOT NULL DEFAULT 'queued'
                 CHECK (status IN ('queued', 'running', 'waiting_owner', 'done', 'failed', 'cancelled')),
    progress     TEXT NOT NULL DEFAULT '',
    result       TEXT NOT NULL DEFAULT '{}',   -- JSON (finished phases are kept here: resumable)
    error        TEXT,
    parent_id    INTEGER REFERENCES work_orders(id) ON DELETE SET NULL,
    created_by   TEXT NOT NULL DEFAULT 'owner' CHECK (created_by IN ('owner', 'agent')),
    attempts     INTEGER NOT NULL DEFAULT 0,
    not_before   TEXT,                          -- YYYY-MM-DD: not started before this day (follow-ups)
    conversation_id INTEGER REFERENCES conversations(id) ON DELETE SET NULL,
    created_at   TEXT NOT NULL,
    started_at   TEXT,
    finished_at  TEXT
);
CREATE INDEX idx_work_orders_queue ON work_orders(department, status, id);
CREATE INDEX idx_work_orders_prospect ON work_orders(prospect_id);
CREATE TABLE sites (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    prospect_id  INTEGER NOT NULL UNIQUE REFERENCES prospects(id) ON DELETE CASCADE,
    slug         TEXT NOT NULL UNIQUE,
    folder       TEXT NOT NULL,
    status       TEXT NOT NULL DEFAULT 'building' CHECK (status IN ('building', 'ready', 'failed')),
    theme        TEXT,
    model        TEXT,
    content      TEXT NOT NULL DEFAULT '{}',   -- JSON
    created_at   TEXT NOT NULL,
    updated_at   TEXT NOT NULL
);
CREATE TABLE outreach_drafts (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    prospect_id  INTEGER NOT NULL REFERENCES prospects(id) ON DELETE CASCADE,
    site_id      INTEGER REFERENCES sites(id) ON DELETE SET NULL,
    order_id     INTEGER REFERENCES work_orders(id) ON DELETE SET NULL,
    kind         TEXT NOT NULL DEFAULT 'first' CHECK (kind IN ('first', 'follow_up')),
    subject      TEXT NOT NULL,
    body         TEXT NOT NULL,
    status       TEXT NOT NULL DEFAULT 'draft' CHECK (status IN ('draft', 'approved', 'sent', 'discarded')),
    created_at   TEXT NOT NULL,
    updated_at   TEXT NOT NULL,
    sent_at      TEXT
);
CREATE INDEX idx_outreach_status ON outreach_drafts(status, id);
PRAGMA user_version = 8;
COMMIT;
"""

# V9: what the owner knows about a business, used by Web Studio: its colours, its personality, and
# facts the owner vouches for (the copy may state these; it may not invent others).
_MIGRATE_V9 = """
BEGIN;
ALTER TABLE prospects ADD COLUMN brand_colors TEXT NOT NULL DEFAULT '';
ALTER TABLE prospects ADD COLUMN personality  TEXT NOT NULL DEFAULT '';
ALTER TABLE prospects ADD COLUMN facts        TEXT NOT NULL DEFAULT '';
PRAGMA user_version = 9;
COMMIT;
"""

# V10: summaries of older messages, sent to the model in their place when a chat outgrows its
# context (compaction). Stored messages are never changed; the latest row is the active summary.
_MIGRATE_V10 = """
BEGIN;
CREATE TABLE context_summaries (
    id                  INTEGER PRIMARY KEY AUTOINCREMENT,
    conversation_id     INTEGER NOT NULL REFERENCES conversations(id) ON DELETE CASCADE,
    through_message_id  INTEGER NOT NULL,
    content             TEXT NOT NULL,
    provider            TEXT,
    model               TEXT,
    folded_count        INTEGER NOT NULL,
    created_at          TEXT NOT NULL
);
CREATE INDEX idx_context_summaries_conv ON context_summaries(conversation_id, id);
PRAGMA user_version = 10;
COMMIT;
"""

# V11: what a reply cost (tokens, speed, time: see backend/nous/metrics.py), and which conversations are
# a department's working transcript rather than a chat. Seen live: 81 of the owner's 83 "chats" were
# transcripts of site builds, so the history could not be used. Transcripts created before this version
# are recognised by their title and by the prompt they start with (every department prompt opens with
# today's date); one the owner renamed or started himself stays a chat.
_MIGRATE_V11 = """
BEGIN;
ALTER TABLE messages ADD COLUMN stats TEXT;         -- JSON, on assistant messages
ALTER TABLE conversations ADD COLUMN origin TEXT NOT NULL DEFAULT 'chat';   -- chat | department
UPDATE conversations SET origin = 'department'
WHERE id IN (SELECT conversation_id FROM work_orders WHERE conversation_id IS NOT NULL)
   OR ((title LIKE 'Director · %' OR title LIKE 'Sales · %' OR title LIKE 'Web Studio · %' OR title LIKE 'Outreach · %')
       AND (SELECT m.content FROM messages m WHERE m.conversation_id = conversations.id ORDER BY m.id LIMIT 1) LIKE 'Today is %');
PRAGMA user_version = 11;
COMMIT;
"""

_JSON_MESSAGE_FIELDS = ("tool_calls", "attachments", "citations", "stats")


def utcnow() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="microseconds").replace("+00:00", "Z")


def _clean_title(title: str | None) -> str:
    cleaned = " ".join(str(title or "").split())[:MAX_TITLE_LENGTH]
    return cleaned or DEFAULT_TITLE


# Constant SQL fragment (no user input): next value of the recency sequence.
_NEXT_ACTIVITY = "SELECT COALESCE(MAX(activity), 0) + 1 FROM conversations"

_CONVERSATION_COLUMNS = """
    c.id, c.title, c.provider, c.model, c.origin, c.created_at, c.updated_at,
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
        # Autocommit connection: the migration scripts manage their own transactions, and
        # foreign keys must be off while a referenced table is rebuilt.
        conn = sqlite3.connect(self.path, timeout=10, isolation_level=None)
        try:
            conn.execute("PRAGMA journal_mode = WAL")
            version = conn.execute("PRAGMA user_version").fetchone()[0]
            fresh = version == 0
            if version < 1:
                conn.executescript("BEGIN;" + SCHEMA_V1 + "PRAGMA user_version = 1; COMMIT;")
                version = 1
            if version < 2:
                if not fresh:
                    self._backup(conn, version)
                conn.execute("PRAGMA foreign_keys = OFF")
                conn.executescript(_MIGRATE_V2)
                conn.execute("PRAGMA foreign_keys = ON")
                broken = conn.execute("PRAGMA foreign_key_check").fetchall()
                if broken:
                    raise RuntimeError(f"Schema migration left broken references: {broken[:5]}")
                version = 2
            if version < 3:
                if not fresh:
                    self._backup(conn, version)
                conn.executescript(_MIGRATE_V3)
                version = 3
            if version < 4:
                if not fresh:
                    self._backup(conn, version)
                conn.executescript(_MIGRATE_V4)
                version = 4
            if version < 5:
                if not fresh:
                    self._backup(conn, version)
                conn.executescript(_MIGRATE_V5)
                version = 5
            if version < 6:
                if not fresh:
                    self._backup(conn, version)
                conn.executescript(_MIGRATE_V6)
                version = 6
            if version < 7:
                if not fresh:
                    self._backup(conn, version)
                conn.executescript(_MIGRATE_V7)
                version = 7
            if version < 8:
                if not fresh:
                    self._backup(conn, version)
                conn.executescript(_MIGRATE_V8)
                version = 8
            if version < 9:
                if not fresh:
                    self._backup(conn, version)
                conn.executescript(_MIGRATE_V9)
                version = 9
            if version < 10:
                if not fresh:
                    self._backup(conn, version)
                conn.executescript(_MIGRATE_V10)
                version = 10
            if version < 11:
                if not fresh:
                    self._backup(conn, version)
                conn.executescript(_MIGRATE_V11)
        finally:
            conn.close()

    def _backup(self, conn: sqlite3.Connection, version: int) -> Path:
        """Copy the database (consistently, WAL included) before changing its schema."""
        target = self.path.with_name(f"{self.path.stem}.v{version}-backup{self.path.suffix}")
        if not target.exists():
            backup = sqlite3.connect(target)
            try:
                conn.backup(backup)
            finally:
                backup.close()
        return target

    # --- conversations --------------------------------------------------

    def create_conversation(
        self, title: str | None = None, provider: str | None = None, model: str | None = None, *, origin: str = "chat"
    ) -> dict[str, Any]:
        if origin not in ORIGINS:
            raise ValueError(f"Invalid origin: {origin!r}")
        now = utcnow()
        with self._connect() as conn:
            cursor = conn.execute(
                "INSERT INTO conversations (title, provider, model, origin, activity, created_at, updated_at) "
                f"VALUES (?, ?, ?, ?, ({_NEXT_ACTIVITY}), ?, ?)",
                (_clean_title(title), provider, model, origin, now, now),
            )
            conversation_id = cursor.lastrowid
        return self.get_conversation(conversation_id)  # type: ignore[return-value]

    def list_conversations(self, origin: str | None = None) -> list[dict[str, Any]]:
        """Most recent first; ``origin`` keeps only chats or only departments' transcripts."""
        with self._connect() as conn:
            rows = conn.execute(
                f"SELECT {_CONVERSATION_COLUMNS} FROM conversations c "
                "WHERE ? IS NULL OR c.origin = ? ORDER BY c.activity DESC, c.id DESC",
                (origin, origin),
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
        tool_calls: list[dict[str, Any]] | None = None,
        tool_call_id: str | None = None,
        tool_name: str | None = None,
        attachments: list[dict[str, Any]] | None = None,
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
                "INSERT INTO messages (conversation_id, role, content, status, provider, model, "
                "tool_calls, tool_call_id, tool_name, attachments, created_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    conversation_id,
                    role,
                    str(content),
                    status,
                    provider,
                    model,
                    json.dumps(tool_calls) if tool_calls else None,
                    tool_call_id,
                    tool_name,
                    json.dumps(attachments) if attachments else None,
                    now,
                ),
            )
            conn.execute(
                f"UPDATE conversations SET updated_at = ?, activity = ({_NEXT_ACTIVITY}) WHERE id = ?",
                (now, conversation_id),
            )
            message_id = cursor.lastrowid
        return self.get_message(message_id)  # type: ignore[return-value]

    @staticmethod
    def _message(row: sqlite3.Row) -> dict[str, Any]:
        message = dict(row)
        for key in _JSON_MESSAGE_FIELDS:
            if message.get(key):
                message[key] = json.loads(message[key])
        return message

    def get_message(self, message_id: int) -> dict[str, Any] | None:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM messages WHERE id = ?", (message_id,)).fetchone()
        return self._message(row) if row else None

    def update_message(
        self,
        message_id: int,
        *,
        content: str | None = None,
        thinking: str | None = None,
        status: str | None = None,
        error: str | None = None,
        tool_calls: list[dict[str, Any]] | None = None,
        citations: list[dict[str, Any]] | None = None,
        stats: dict[str, Any] | None = None,
    ) -> dict[str, Any] | None:
        if status is not None and status not in STATUSES:
            raise ValueError(f"Invalid status: {status!r}")
        with self._connect() as conn:
            conn.execute(
                "UPDATE messages SET content = COALESCE(?, content), "
                "thinking = COALESCE(?, thinking), status = COALESCE(?, status), "
                "error = COALESCE(?, error), tool_calls = COALESCE(?, tool_calls), "
                "citations = COALESCE(?, citations), stats = COALESCE(?, stats) WHERE id = ?",
                (
                    content, thinking, status, error,
                    json.dumps(tool_calls) if tool_calls else None,
                    json.dumps(citations) if citations else None,
                    json.dumps(stats) if stats else None,
                    message_id,
                ),
            )
        return self.get_message(message_id)

    # --- context summaries (compaction) ------------------------------

    def add_summary(
        self,
        conversation_id: int,
        *,
        through_message_id: int,
        content: str,
        folded_count: int,
        provider: str | None,
        model: str | None,
    ) -> dict[str, Any]:
        with self._connect() as conn:
            cursor = conn.execute(
                "INSERT INTO context_summaries (conversation_id, through_message_id, content, provider, model, "
                "folded_count, created_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
                (conversation_id, through_message_id, content, provider, model, folded_count, utcnow()),
            )
            row = conn.execute("SELECT * FROM context_summaries WHERE id = ?", (cursor.lastrowid,)).fetchone()
        return dict(row)

    def latest_summary(self, conversation_id: int) -> dict[str, Any] | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM context_summaries WHERE conversation_id = ? ORDER BY id DESC LIMIT 1",
                (conversation_id,),
            ).fetchone()
        return dict(row) if row else None

    def list_summaries(self, conversation_id: int) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM context_summaries WHERE conversation_id = ? ORDER BY id", (conversation_id,)
            ).fetchall()
        return [dict(r) for r in rows]

    def get_messages(self, conversation_id: int) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM messages WHERE conversation_id = ? ORDER BY id",
                (conversation_id,),
            ).fetchall()
        return [self._message(row) for row in rows]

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

    # --- audit log ------------------------------------------------------

    def append_audit(
        self,
        *,
        tool: str,
        arguments: dict[str, Any],
        decision: str,
        decided_by: str,
        status: str,
        risk: str | None = None,
        conversation_id: int | None = None,
        message_id: int | None = None,
        result: str | None = None,
        error: str | None = None,
        duration_ms: int | None = None,
    ) -> dict[str, Any]:
        """Record one tool action. Entries can never be changed or removed."""
        with self._connect() as conn:
            cursor = conn.execute(
                "INSERT INTO audit_log (created_at, conversation_id, message_id, tool, risk, arguments, "
                "decision, decided_by, status, result_preview, result_size, error, duration_ms) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    utcnow(),
                    conversation_id,
                    message_id,
                    tool,
                    risk,
                    json.dumps(arguments, ensure_ascii=False),
                    decision,
                    decided_by,
                    status,
                    result[:500] if result is not None else None,
                    len(result) if result is not None else None,
                    error,
                    duration_ms,
                ),
            )
            row = conn.execute("SELECT * FROM audit_log WHERE id = ?", (cursor.lastrowid,)).fetchone()
        return self._audit(row)

    @staticmethod
    def _audit(row: sqlite3.Row) -> dict[str, Any]:
        entry = dict(row)
        entry["arguments"] = json.loads(entry["arguments"])
        return entry

    def list_audit(self, limit: int = 100, before_id: int | None = None) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM audit_log WHERE (? IS NULL OR id < ?) ORDER BY id DESC LIMIT ?",
                (before_id, before_id, max(1, min(limit, 500))),
            ).fetchall()
        return [self._audit(row) for row in rows]

    # --- library ----------------------------------------------------------

    @staticmethod
    def _library_item(row: sqlite3.Row) -> dict[str, Any]:
        item = dict(row)
        item["profile"] = json.loads(item["profile"])
        item["meta"] = json.loads(item["meta"]) if item.get("meta") else None
        return item

    def add_library_item(
        self,
        *,
        name: str,
        stored_name: str,
        kind: str,
        fmt: str,
        size_bytes: int,
        sha256: str,
        profile: dict[str, Any],
        origin: str = "upload",
        meta: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        with self._connect() as conn:
            cursor = conn.execute(
                "INSERT INTO library_items (name, stored_name, kind, format, size_bytes, sha256, profile, origin, meta, created_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    name, stored_name, kind, fmt, size_bytes, sha256,
                    json.dumps(profile, ensure_ascii=False), origin,
                    json.dumps(meta, ensure_ascii=False) if meta else None, utcnow(),
                ),
            )
            row = conn.execute("SELECT * FROM library_items WHERE id = ?", (cursor.lastrowid,)).fetchone()
        return self._library_item(row)

    def list_library(self) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute("SELECT * FROM library_items ORDER BY id DESC").fetchall()
        return [self._library_item(row) for row in rows]

    def get_library_item(self, item_id: int) -> dict[str, Any] | None:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM library_items WHERE id = ?", (item_id,)).fetchone()
        return self._library_item(row) if row else None

    def find_library_item(self, sha256: str) -> dict[str, Any] | None:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM library_items WHERE sha256 = ?", (sha256,)).fetchone()
        return self._library_item(row) if row else None

    def delete_library_item(self, item_id: int) -> bool:
        with self._connect() as conn:
            cursor = conn.execute("DELETE FROM library_items WHERE id = ?", (item_id,))
        return cursor.rowcount > 0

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
