"""The company's shared records: work orders, sites, outreach drafts and the agency profile.

A work order is one piece of work for one department ("build a site for Crumb & Co"). Orders are
queued, run by their department, may wait for the owner, and end done, failed or cancelled. When a
department finishes, it hands off by creating the next order, with ``parent_id`` pointing back.
Finished phases are kept in ``result`` so an interrupted order resumes where it stopped.
"""

from __future__ import annotations

import json
from datetime import date, datetime, timezone
from typing import Any

from backend.mnemosyne.store import utcnow

DEPARTMENTS = ("director", "sales", "web_studio", "outreach")
DEPARTMENT_LABELS = {"director": "Director", "sales": "Sales", "web_studio": "Web Studio", "outreach": "Outreach"}
# What each department can be asked to do (kind → label).
KINDS: dict[str, dict[str, str]] = {
    "director": {"assign": "Open orders for a department"},
    "sales": {"qualify": "Qualify the business", "find_contact": "Find contact details", "follow_up": "Follow up"},
    "web_studio": {"build_site": "Build the website", "revise_site": "Revise the website"},
    "outreach": {"draft_email": "Draft the outreach email", "draft_follow_up": "Draft a follow-up email"},
}
STATUSES = ("queued", "running", "waiting_owner", "done", "failed", "cancelled")
OPEN = ("queued", "running", "waiting_owner")
_ORDER_FIELDS = {"progress", "result", "error", "started_at", "finished_at", "attempts", "conversation_id", "input"}

DEFAULT_PROFILE: dict[str, Any] = {
    "owner_name": "",
    "agency_name": "",
    "reply_email": "",
    "postal_address": "",
    "offer": "If you like it, I can put it online for you and keep it up to date. Happy to talk through what it would cost.",
    "follow_up_days": 7,
    "auto_handoff": {d: True for d in DEPARTMENTS},
    "models": {d: None for d in DEPARTMENTS},
}
PROFILE_LIMITS = {"owner_name": 120, "agency_name": 120, "reply_email": 200, "postal_address": 300, "offer": 600}
SETTINGS_KEY = "agora"


class OrderError(ValueError):
    pass


def _loads(text: str | None) -> Any:
    try:
        return json.loads(text) if text else {}
    except ValueError:
        return {}


# --- the agency profile ----------------------------------------------------------------------------


def load_profile(store: Any) -> dict[str, Any]:
    stored = store.get_settings().get(SETTINGS_KEY) or {}
    profile = json.loads(json.dumps(DEFAULT_PROFILE))
    for key, limit in PROFILE_LIMITS.items():
        if isinstance(stored.get(key), str):
            profile[key] = stored[key].strip()[:limit]
    if isinstance(stored.get("follow_up_days"), int) and 1 <= stored["follow_up_days"] <= 90:
        profile["follow_up_days"] = stored["follow_up_days"]
    for department in DEPARTMENTS:
        handoff = (stored.get("auto_handoff") or {}).get(department)
        if isinstance(handoff, bool):
            profile["auto_handoff"][department] = handoff
        model = (stored.get("models") or {}).get(department)
        if isinstance(model, str) and model.strip():
            profile["models"][department] = model.strip()[:200]
    return profile


def save_profile(store: Any, changes: dict[str, Any]) -> dict[str, Any]:
    current = load_profile(store)
    for key, limit in PROFILE_LIMITS.items():
        if key in changes and changes[key] is not None:
            current[key] = str(changes[key]).strip()[:limit]
    if changes.get("follow_up_days") is not None:
        days = int(changes["follow_up_days"])
        if not 1 <= days <= 90:
            raise OrderError("The follow-up delay must be between 1 and 90 days")
        current["follow_up_days"] = days
    for group in ("auto_handoff", "models"):
        for department, value in (changes.get(group) or {}).items():
            if department not in DEPARTMENTS:
                raise OrderError(f"Unknown department: {department}")
            if group == "auto_handoff":
                current[group][department] = bool(value)
            else:
                current[group][department] = str(value).strip()[:200] or None if value else None
    store.save_settings({SETTINGS_KEY: current})
    return current


# --- work orders -----------------------------------------------------------------------------------


class WorkOrders:
    def __init__(self, store: Any) -> None:
        self.store = store

    @staticmethod
    def _row(row: Any) -> dict[str, Any]:
        order = dict(row)
        order["input"] = _loads(order["input"])
        order["result"] = _loads(order["result"])
        order["department_label"] = DEPARTMENT_LABELS[order["department"]]
        order["kind_label"] = KINDS[order["department"]].get(order["kind"], order["kind"])
        return order

    def _select(self, where: str = "1 = 1", params: tuple[Any, ...] = (), limit: int = 500) -> list[dict[str, Any]]:
        sql = (
            "SELECT w.*, p.name AS prospect_name FROM work_orders w LEFT JOIN prospects p ON p.id = w.prospect_id "
            f"WHERE {where} ORDER BY w.id DESC LIMIT ?"  # ``where`` is always a constant from this module
        )
        with self.store._connect() as conn:
            return [self._row(r) for r in conn.execute(sql, (*params, limit))]

    def get(self, order_id: int) -> dict[str, Any] | None:
        found = self._select("w.id = ?", (order_id,), 1)
        return found[0] if found else None

    def list(self, *, department: str | None = None, prospect_id: int | None = None, limit: int = 200) -> list[dict[str, Any]]:
        if department and department not in DEPARTMENTS:
            raise OrderError(f"department must be one of: {', '.join(DEPARTMENTS)}")
        if department and prospect_id:
            return self._select("w.department = ? AND w.prospect_id = ?", (department, prospect_id), limit)
        if department:
            return self._select("w.department = ?", (department,), limit)
        if prospect_id:
            return self._select("w.prospect_id = ?", (prospect_id,), limit)
        return self._select(limit=limit)

    def board(self) -> list[dict[str, Any]]:
        """What the Floor shows: everything open, plus what finished or failed in the last two days."""
        with self.store._connect() as conn:
            cutoff = conn.execute("SELECT strftime('%Y-%m-%dT%H:%M:%fZ', 'now', '-2 days')").fetchone()[0]
        return self._select("w.status IN ('queued', 'running', 'waiting_owner') OR w.created_at >= ? OR w.finished_at >= ?", (cutoff, cutoff), 300)

    def create(
        self,
        department: str,
        kind: str,
        *,
        prospect_id: int | None = None,
        input: dict[str, Any] | None = None,
        parent_id: int | None = None,
        created_by: str = "owner",
        not_before: str | None = None,
    ) -> dict[str, Any]:
        if department not in DEPARTMENTS:
            raise OrderError(f"department must be one of: {', '.join(DEPARTMENTS)}")
        if kind not in KINDS[department]:
            raise OrderError(f"{DEPARTMENT_LABELS[department]} does: {', '.join(KINDS[department])}")
        if created_by not in ("owner", "agent"):
            raise OrderError("created_by is owner or agent")
        if not_before is not None:
            date.fromisoformat(not_before)
        with self.store._connect() as conn:
            order_id = conn.execute(
                "INSERT INTO work_orders (department, kind, prospect_id, input, parent_id, created_by, not_before, created_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (department, kind, prospect_id, json.dumps(input or {}, ensure_ascii=False), parent_id, created_by, not_before, utcnow()),
            ).lastrowid
        return self.get(order_id)  # type: ignore[return-value]

    def open_for(self, department: str, kind: str, prospect_id: int) -> dict[str, Any] | None:
        """An unfinished order of this kind for this business (so the same work is not queued twice)."""
        found = self._select(
            "w.department = ? AND w.kind = ? AND w.prospect_id = ? AND w.status IN ('queued', 'running', 'waiting_owner')",
            (department, kind, prospect_id),
            1,
        )
        return found[0] if found else None

    def set(self, order_id: int, status: str | None = None, **fields: Any) -> dict[str, Any]:
        if not set(fields) <= _ORDER_FIELDS:
            raise ValueError(f"Unknown order fields: {set(fields) - _ORDER_FIELDS}")
        if status is not None and status not in STATUSES:
            raise ValueError(f"Unknown status {status}")
        values = {k: (json.dumps(v, ensure_ascii=False) if k in ("result", "input") else v) for k, v in fields.items()}
        if status is not None:
            values = {"status": status, **values}
        if values:
            columns = ", ".join(f"{name} = ?" for name in values)  # names come from _ORDER_FIELDS / status
            with self.store._connect() as conn:
                conn.execute(f"UPDATE work_orders SET {columns} WHERE id = ?", (*values.values(), order_id))
        return self.get(order_id)  # type: ignore[return-value]

    def next_queued(self, department: str, first: set[int] | frozenset[int] = frozenset()) -> dict[str, Any] | None:
        """The oldest queued order that is due; orders in ``first`` (interrupted by a restart) go ahead."""
        today = date.today().isoformat()
        found = self._select(
            "w.department = ? AND w.status = 'queued' AND (w.not_before IS NULL OR w.not_before <= ?)", (department, today), 500
        )
        resumed = [o for o in found if o["id"] in first]
        return (resumed or found)[-1] if found else None  # the oldest

    def recover(self) -> list[int]:
        """After a restart: running orders go back to the queue (their finished phases are kept)."""
        with self.store._connect() as conn:
            ids = [r[0] for r in conn.execute("SELECT id FROM work_orders WHERE status = 'running'")]
            conn.execute("UPDATE work_orders SET status = 'queued' WHERE status = 'running'")
        return ids

    def counts(self) -> dict[str, dict[str, int]]:
        # "Today" is the owner's day; finished_at is UTC (comparing the dates counted yesterday evening too).
        midnight = datetime.now().astimezone().replace(hour=0, minute=0, second=0, microsecond=0)
        since = midnight.astimezone(timezone.utc).isoformat(timespec="microseconds").replace("+00:00", "Z")
        with self.store._connect() as conn:
            rows = conn.execute(
                "SELECT department, status, COUNT(*) FROM work_orders "
                "WHERE status IN ('queued', 'running', 'waiting_owner') OR (status IN ('done', 'failed') AND finished_at >= ?) "
                "GROUP BY department, status",
                (since,),
            ).fetchall()
        result = {d: {s: 0 for s in STATUSES} for d in DEPARTMENTS}
        for department, status, n in rows:
            result[department][status] = n
        return result


# --- sites -----------------------------------------------------------------------------------------


class Sites:
    def __init__(self, store: Any) -> None:
        self.store = store

    @staticmethod
    def _row(row: Any) -> dict[str, Any]:
        site = dict(row)
        site["content"] = _loads(site["content"])
        return site

    def get(self, site_id: int) -> dict[str, Any] | None:
        with self.store._connect() as conn:
            row = conn.execute(
                "SELECT s.*, p.name AS prospect_name FROM sites s JOIN prospects p ON p.id = s.prospect_id WHERE s.id = ?", (site_id,)
            ).fetchone()
        return self._row(row) if row else None

    def for_prospect(self, prospect_id: int) -> dict[str, Any] | None:
        with self.store._connect() as conn:
            row = conn.execute(
                "SELECT s.*, p.name AS prospect_name FROM sites s JOIN prospects p ON p.id = s.prospect_id WHERE s.prospect_id = ?",
                (prospect_id,),
            ).fetchone()
        return self._row(row) if row else None

    def list(self) -> list[dict[str, Any]]:
        with self.store._connect() as conn:
            return [
                self._row(r)
                for r in conn.execute("SELECT s.*, p.name AS prospect_name FROM sites s JOIN prospects p ON p.id = s.prospect_id ORDER BY s.updated_at DESC")
            ]

    def slug_taken(self, slug: str, prospect_id: int) -> bool:
        with self.store._connect() as conn:
            return conn.execute("SELECT 1 FROM sites WHERE slug = ? AND prospect_id != ?", (slug, prospect_id)).fetchone() is not None

    def save(self, prospect_id: int, *, slug: str, folder: str, status: str, theme: str | None, model: str | None, content: dict[str, Any]) -> dict[str, Any]:
        now = utcnow()
        with self.store._connect() as conn:
            conn.execute(
                "INSERT INTO sites (prospect_id, slug, folder, status, theme, model, content, created_at, updated_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?) ON CONFLICT(prospect_id) DO UPDATE SET slug = excluded.slug, "
                "folder = excluded.folder, status = excluded.status, theme = excluded.theme, model = excluded.model, "
                "content = excluded.content, updated_at = excluded.updated_at",
                (prospect_id, slug, folder, status, theme, model, json.dumps(content, ensure_ascii=False), now, now),
            )
        return self.for_prospect(prospect_id)  # type: ignore[return-value]

    def set_status(self, prospect_id: int, status: str) -> None:
        with self.store._connect() as conn:
            conn.execute("UPDATE sites SET status = ?, updated_at = ? WHERE prospect_id = ?", (status, utcnow(), prospect_id))


# --- outreach drafts -------------------------------------------------------------------------------


class Drafts:
    def __init__(self, store: Any) -> None:
        self.store = store

    def get(self, draft_id: int) -> dict[str, Any] | None:
        with self.store._connect() as conn:
            row = conn.execute(
                "SELECT d.*, p.name AS prospect_name, p.email AS prospect_email FROM outreach_drafts d "
                "JOIN prospects p ON p.id = d.prospect_id WHERE d.id = ?",
                (draft_id,),
            ).fetchone()
        return dict(row) if row else None

    def list(self, *, status: str | None = None) -> list[dict[str, Any]]:
        sql = (
            "SELECT d.*, p.name AS prospect_name, p.email AS prospect_email FROM outreach_drafts d "
            "JOIN prospects p ON p.id = d.prospect_id"
        )
        params: tuple[Any, ...] = ()
        if status:
            sql += " WHERE d.status = ?"
            params = (status,)
        with self.store._connect() as conn:
            return [dict(r) for r in conn.execute(sql + " ORDER BY d.id DESC LIMIT 300", params)]

    def create(self, prospect_id: int, *, site_id: int | None, order_id: int | None, kind: str, subject: str, body: str) -> dict[str, Any]:
        now = utcnow()
        with self.store._connect() as conn:
            draft_id = conn.execute(
                "INSERT INTO outreach_drafts (prospect_id, site_id, order_id, kind, subject, body, created_at, updated_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (prospect_id, site_id, order_id, kind, subject, body, now, now),
            ).lastrowid
        return self.get(draft_id)  # type: ignore[return-value]

    def for_order(self, order_id: int) -> dict[str, Any] | None:
        with self.store._connect() as conn:
            row = conn.execute("SELECT id FROM outreach_drafts WHERE order_id = ? ORDER BY id DESC LIMIT 1", (order_id,)).fetchone()
        return self.get(row[0]) if row else None

    def update(self, draft_id: int, **fields: Any) -> dict[str, Any]:
        allowed = {"subject", "body", "status", "sent_at"}
        if not set(fields) <= allowed:
            raise ValueError(f"Unknown draft fields: {set(fields) - allowed}")
        columns = ", ".join(f"{name} = ?" for name in fields)  # names come from ``allowed``
        with self.store._connect() as conn:
            conn.execute(f"UPDATE outreach_drafts SET {columns}, updated_at = ? WHERE id = ?", (*fields.values(), utcnow(), draft_id))
        return self.get(draft_id)  # type: ignore[return-value]
