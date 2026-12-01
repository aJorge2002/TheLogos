"""Incognito chats: conversations that keep nothing.

Each incognito chat gets its own throwaway database, Library folder and code workspace under
``data/incognito/<random id>``, so every existing part of The Logos (the agent loop, tools, image
creation) works unchanged while nothing reaches the real history or Library. The folder is
deleted when the chat ends: when the user leaves it, closes the window, after a long idle time,
when the server stops — and anything left by a crash is deleted when the server starts.

The audit log is the one thing incognito does not skip: it records that an action happened (tool,
risk, decision, outcome, duration) without its content (arguments, results, errors, ids).
"""

from __future__ import annotations

import logging
import secrets
import shutil
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from backend.mnemosyne import Mnemosyne
from backend.mnemosyne.library import Library
from backend.poiesis.brand import SETTINGS_KEY as BRAND_KEY

log = logging.getLogger("logos.incognito")

TITLE = "Incognito chat"
# Ids start far above the real database's, so an incognito chat can never be mistaken for a saved
# one (e.g. inherit its "Allow for this conversation" grants).
ID_START = 1_000_000_000
IDLE_LIMIT_S = 6 * 3600


class AuditWithoutContent:
    """The incognito chat's database, except that audit entries go to the real, permanent audit
    log — stripped of everything that could reveal what the chat was about."""

    def __init__(self, store: Mnemosyne, audit: Mnemosyne) -> None:
        self._store = store
        self._audit = audit

    def __getattr__(self, name: str) -> Any:
        return getattr(self._store, name)

    def append_audit(
        self,
        *,
        tool: str,
        decision: str,
        decided_by: str,
        status: str,
        risk: str | None = None,
        duration_ms: int | None = None,
        **_content: Any,  # arguments, result, error, conversation and message ids: never kept
    ) -> dict[str, Any]:
        return self._audit.append_audit(
            tool=tool,
            arguments={"incognito": True},
            decision=decision,
            decided_by=decided_by,
            status=status,
            risk=risk,
            duration_ms=duration_ms,
        )


@dataclass
class IncognitoSession:
    id: str
    folder: Path
    store: AuditWithoutContent
    library: Library
    workspace: Path
    conversation: dict[str, Any]
    last_used: float = field(default_factory=time.monotonic)


class IncognitoSessions:
    def __init__(self, root: Path, store: Mnemosyne) -> None:
        self.root = Path(root)
        self.store = store
        self._sessions: dict[str, IncognitoSession] = {}
        self._lock = threading.Lock()
        _remove(self.root)  # left by a crash or a forced stop: never kept across a restart
        self.root.mkdir(parents=True, exist_ok=True)

    def start(self) -> IncognitoSession:
        self._end_idle()
        session_id = secrets.token_urlsafe(18)
        folder = self.root / session_id
        temp = Mnemosyne(folder / "logos.db")
        with temp._connect() as conn:
            tables = [row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table' AND sql LIKE '%AUTOINCREMENT%'")]
            conn.executemany("INSERT INTO sqlite_sequence (name, seq) VALUES (?, ?)", [(t, ID_START - 1) for t in tables])
        brand = self.store.get_settings().get(BRAND_KEY)
        if brand:  # finished marketing images still use the brand kit
            temp.save_settings({BRAND_KEY: brand})
        workspace = folder / "workspace"
        workspace.mkdir()
        session = IncognitoSession(
            id=session_id,
            folder=folder,
            store=AuditWithoutContent(temp, self.store),
            library=Library(temp, folder / "library"),
            workspace=workspace,
            conversation=temp.create_conversation(title=TITLE),
        )
        with self._lock:
            self._sessions[session_id] = session
        return session

    def get(self, session_id: str) -> IncognitoSession | None:
        with self._lock:
            session = self._sessions.get(session_id)
        if session is not None:
            session.last_used = time.monotonic()
        return session

    def end(self, session_id: str) -> None:
        with self._lock:
            session = self._sessions.pop(session_id, None)
        if session is not None:
            _remove(session.folder)

    def end_all(self) -> None:
        with self._lock:
            ids = list(self._sessions)
        for session_id in ids:
            self.end(session_id)
        _remove(self.root)

    def _end_idle(self) -> None:
        now = time.monotonic()
        with self._lock:
            idle = [sid for sid, s in self._sessions.items() if now - s.last_used > IDLE_LIMIT_S]
        for session_id in idle:
            self.end(session_id)
        # Folders whose deletion failed earlier (a file still in use on Windows): try again.
        with self._lock:
            live = set(self._sessions)
        if self.root.is_dir():
            for folder in self.root.iterdir():
                if folder.name not in live:
                    _remove(folder)


def _remove(path: Path) -> None:
    if not path.exists():
        return
    shutil.rmtree(path, ignore_errors=True)
    if path.exists():
        log.warning("Could not delete all of %s yet; it will be deleted later", path.name)
