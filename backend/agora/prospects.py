"""Prospects and customers: who they are, where they stand, what happens next.

The pipeline follows the agency's work: a business is *found* (ideally one without a website),
a site is built for it, it is *contacted*, it *replied*, and it is *won* or *lost*. Every change
is recorded in the prospect's activity log, with who made it (the user, or the agent after the
user approved it).
"""

from __future__ import annotations

import csv
import io
import re
from datetime import date
from typing import Any

STAGES = ("found", "site_built", "contacted", "replied", "won", "lost")
STAGE_LABELS = {
    "found": "Found",
    "site_built": "Site built",
    "contacted": "Contacted",
    "replied": "Replied",
    "won": "Won",
    "lost": "Lost",
}
FIELDS = ("name", "category", "location", "contact", "email", "phone", "website", "next_action", "notes", "brand_colors", "personality", "facts")
LIMITS = {
    "name": 200, "category": 100, "location": 300, "contact": 200, "email": 200, "phone": 60, "website": 300, "next_action": 500,
    "notes": 5000, "brand_colors": 200, "personality": 500, "facts": 2000,
}
MULTILINE = ("notes", "facts")  # keep line breaks
MAX_IMPORT_ROWS = 5000
# Column names people use in spreadsheets and exports → our fields.
_COLUMNS = {
    "name": ("name", "business", "business name", "company", "company name", "title"),
    "category": ("category", "type", "industry", "categories", "business type"),
    "location": ("location", "address", "city", "town", "full address", "street", "area", "neighborhood", "neighbourhood"),
    "contact": ("contact", "owner", "person", "contact name"),
    "email": ("email", "e-mail", "email address", "mail"),
    "phone": ("phone", "telephone", "phone number", "tel", "mobile"),
    "website": ("website", "url", "site", "web", "homepage"),
    "notes": ("notes", "note", "description", "comments"),
    "brand_colors": ("colors", "colours", "brand colors", "brand colours"),
    "personality": ("personality", "tone", "style"),
    "facts": ("facts", "about"),
}


class ProspectError(ValueError):
    pass


def _today() -> str:
    return date.today().isoformat()


def _date(value: Any) -> str | None:
    if value in (None, ""):
        return None
    text = str(value).strip()
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", text):
        raise ProspectError("Dates are written YYYY-MM-DD, e.g. 2026-12-08")
    try:
        date.fromisoformat(text)
    except ValueError:
        raise ProspectError(f"{text} is not a real date") from None
    return text


def _clean(field: str, value: Any) -> str:
    text = str(value or "").strip()
    if field not in MULTILINE:
        text = " ".join(text.split())
    return text[: LIMITS[field]]


_LINK = re.compile(r"\[([^\]]*)\]\((https?://[^)\s]+)\)")
_IGNORED = {"#", "no", "no.", "nr", "rank", ""}


def _cell(text: str) -> tuple[str, list[str]]:
    """A pasted cell without Markdown: [text](url) → text (the url is returned), **bold** → bold."""
    urls = [m.group(2) for m in _LINK.finditer(text)]
    text = _LINK.sub(lambda m: m.group(1), text)
    text = re.sub(r"(\*\*|__|`)", "", text)
    return " ".join(text.split()), urls


def parse_table(text: str) -> list[dict[str, str]]:
    """Rows of a CSV, a tab-separated paste or a Markdown table, as prospect fields. Raises
    ValueError when no column holds the business name. Rows without a name are dropped."""
    return [row for row in read_table(text)[0] if row.get("name")]


def read_table(text: str) -> tuple[list[dict[str, str]], dict[str, str]]:
    """(rows, {field: the column it came from}); rows without a name are kept (counted as skipped)."""
    text = text.lstrip("\ufeff").strip()
    lines = [line for line in text.splitlines() if line.strip()]
    if lines and lines[0].lstrip().startswith("|"):
        table = []
        for line in lines:
            cells = [c.strip() for c in line.strip().strip("|").split("|")]
            if all(re.fullmatch(r":?-{2,}:?", c) for c in cells if c):
                continue  # the |---|---| line
            table.append(cells)
        header, body = (table[0], table[1:]) if table else ([], [])
    else:
        try:
            dialect = csv.Sniffer().sniff(text[:4096], delimiters=",;\t")
        except csv.Error:
            dialect = csv.excel
        table = list(csv.reader(io.StringIO(text), dialect=dialect))
        header, body = (table[0], table[1:]) if table else ([], [])
    columns: dict[int, str] = {}
    for index, title in enumerate(header):
        lower = _cell(title)[0].strip().lower()
        if lower in _IGNORED:
            continue
        field = next((f for f, names in _COLUMNS.items() if lower in names), None)
        if field and field not in columns.values():
            columns[index] = field
    titles = {field: _cell(header[index])[0] for index, field in columns.items()}
    if "name" not in columns.values():
        raise ValueError("The list needs a column with the business name (e.g. 'name', 'business' or 'company')")
    rows = []
    for cells in body:
        row: dict[str, str] = {}
        sources: list[str] = []
        for index, field in columns.items():
            value, urls = _cell(cells[index] if index < len(cells) else "")
            sources += urls
            if value:
                row[field] = value
        if sources:
            listed = "Listing: " + ", ".join(dict.fromkeys(sources))
            row["notes"] = (row.get("notes", "") + "\n" + listed).strip()
        rows.append(row)
    return rows, titles


class Prospects:
    def __init__(self, store: Any) -> None:
        self.store = store

    # --- reading -----------------------------------------------------------------------------

    @staticmethod
    def _row(row: Any) -> dict[str, Any]:
        prospect = dict(row)
        prospect["has_website"] = bool(prospect["website"])
        prospect["due"] = bool(prospect["follow_up_on"] and prospect["follow_up_on"] <= _today())
        return prospect

    def get(self, prospect_id: int, *, events: bool = False) -> dict[str, Any] | None:
        with self.store._connect() as conn:
            row = conn.execute("SELECT * FROM prospects WHERE id = ?", (prospect_id,)).fetchone()
            if row is None:
                return None
            prospect = self._row(row)
            if events:
                prospect["events"] = [
                    dict(e) for e in conn.execute("SELECT * FROM prospect_events WHERE prospect_id = ? ORDER BY id DESC", (prospect_id,))
                ]
        return prospect

    def list(
        self,
        *,
        query: str = "",
        stage: str | None = None,
        due: bool = False,
        without_website: bool = False,
        limit: int = 500,
    ) -> list[dict[str, Any]]:
        sql = "SELECT * FROM prospects WHERE 1 = 1"
        params: list[Any] = []
        if stage:
            if stage not in STAGES:
                raise ProspectError(f"stage must be one of: {', '.join(STAGES)}")
            sql += " AND stage = ?"
            params.append(stage)
        if due:
            sql += " AND follow_up_on IS NOT NULL AND follow_up_on <= ? AND stage NOT IN ('won', 'lost')"
            params.append(_today())
        if without_website:
            sql += " AND website = ''"
        for word in query.split()[:6]:
            sql += " AND (name LIKE ? OR category LIKE ? OR location LIKE ? OR contact LIKE ? OR notes LIKE ?)"
            params += [f"%{word}%"] * 5
        # Open work first (closed deals last), then the soonest follow-up, then the most recently touched.
        sql += (
            " ORDER BY CASE WHEN stage IN ('won', 'lost') THEN 1 ELSE 0 END,"
            " CASE WHEN follow_up_on IS NULL THEN 1 ELSE 0 END, follow_up_on, updated_at DESC LIMIT ?"
        )
        params.append(max(1, min(limit, 2000)))
        with self.store._connect() as conn:
            return [self._row(r) for r in conn.execute(sql, params)]

    def count(self) -> int:
        with self.store._connect() as conn:
            return conn.execute("SELECT COUNT(*) FROM prospects").fetchone()[0]

    def pipeline(self) -> dict[str, int]:
        with self.store._connect() as conn:
            counts = dict(conn.execute("SELECT stage, COUNT(*) FROM prospects GROUP BY stage").fetchall())
        return {stage: counts.get(stage, 0) for stage in STAGES}

    # --- changing ----------------------------------------------------------------------------

    def _log(self, conn: Any, prospect_id: int, kind: str, text: str, origin: str) -> None:
        from backend.mnemosyne.store import utcnow

        conn.execute(
            "INSERT INTO prospect_events (prospect_id, kind, text, origin, created_at) VALUES (?, ?, ?, ?, ?)",
            (prospect_id, kind, text[:2000], origin, utcnow()),
        )

    def create(self, values: dict[str, Any], *, origin: str = "user", source: str = "manual") -> dict[str, Any]:
        from backend.mnemosyne.store import utcnow

        cleaned = {f: _clean(f, values.get(f)) for f in FIELDS}
        if not cleaned["name"]:
            raise ProspectError("A prospect needs a name")
        stage = values.get("stage") or "found"
        if stage not in STAGES:
            raise ProspectError(f"stage must be one of: {', '.join(STAGES)}")
        follow_up = _date(values.get("follow_up_on"))
        now = utcnow()
        with self.store._connect() as conn:
            prospect_id = conn.execute(
                # Column names are the FIELDS constants; every value is a bound parameter.
                f"INSERT INTO prospects ({', '.join(FIELDS)}, stage, follow_up_on, source, created_at, updated_at) "
                f"VALUES ({', '.join('?' for _ in FIELDS)}, ?, ?, ?, ?, ?)",
                (*(cleaned[f] for f in FIELDS), stage, follow_up, source[:40], now, now),
            ).lastrowid
            self._log(conn, prospect_id, "import" if source == "import" else "created", f"Added ({STAGE_LABELS[stage]})", origin)
        return self.get(prospect_id)  # type: ignore[return-value]

    def update(self, prospect_id: int, changes: dict[str, Any], *, origin: str = "user", note: str = "") -> dict[str, Any]:
        """Change some fields; every change is logged. ``note`` adds a dated note to the log."""
        from backend.mnemosyne.store import utcnow

        current = self.get(prospect_id)
        if current is None:
            raise KeyError(prospect_id)
        sets: dict[str, Any] = {}
        for field in FIELDS:
            if field in changes and changes[field] is not None:
                value = _clean(field, changes[field])
                if field == "name" and not value:
                    raise ProspectError("A prospect needs a name")
                if value != current[field]:
                    sets[field] = value
        if "stage" in changes and changes["stage"] and changes["stage"] != current["stage"]:
            if changes["stage"] not in STAGES:
                raise ProspectError(f"stage must be one of: {', '.join(STAGES)}")
            sets["stage"] = changes["stage"]
        if "follow_up_on" in changes:
            follow_up = _date(changes["follow_up_on"])
            if follow_up != current["follow_up_on"]:
                sets["follow_up_on"] = follow_up
        if not sets and not note.strip():
            return current
        with self.store._connect() as conn:
            if sets:
                columns = ", ".join(f"{name} = ?" for name in sets)  # names come from FIELDS / fixed keys
                conn.execute(f"UPDATE prospects SET {columns}, updated_at = ? WHERE id = ?", (*sets.values(), utcnow(), prospect_id))
                if "stage" in sets:
                    self._log(conn, prospect_id, "stage", f"{STAGE_LABELS[current['stage']]} → {STAGE_LABELS[sets['stage']]}", origin)
                others = [f for f in sets if f != "stage"]
                if others:
                    described = "; ".join(
                        f"{f.replace('_', ' ')}: {sets[f] or '(cleared)'}" if f not in MULTILINE else f"{f} changed" for f in others
                    )
                    self._log(conn, prospect_id, "update", described, origin)
            else:
                conn.execute("UPDATE prospects SET updated_at = ? WHERE id = ?", (utcnow(), prospect_id))
            if note.strip():
                self._log(conn, prospect_id, "note", note.strip(), origin)
        return self.get(prospect_id)  # type: ignore[return-value]

    def delete(self, prospect_id: int) -> bool:
        with self.store._connect() as conn:
            return conn.execute("DELETE FROM prospects WHERE id = ?", (prospect_id,)).rowcount > 0

    # --- import ------------------------------------------------------------------------------

    def import_csv(self, text: str) -> dict[str, Any]:
        return self.import_text(text)

    def import_text(self, text: str) -> dict[str, Any]:
        """Add businesses from a CSV export or a pasted table (Markdown, tab-separated from a
        spreadsheet). Columns are matched by common names; rows whose name and location match an
        existing prospect are skipped. Links in a pasted table are kept in the notes as sources."""
        try:
            rows, titles = read_table(text)
        except ValueError as exc:
            raise ProspectError(str(exc)) from None
        with self.store._connect() as conn:
            known = {(r[0].lower(), r[1].lower()) for r in conn.execute("SELECT name, location FROM prospects")}
        added = skipped = 0
        ids: list[int] = []
        errors: list[str] = []
        for number, values in enumerate(rows, start=2):
            if number - 1 > MAX_IMPORT_ROWS:
                errors.append(f"Stopped after {MAX_IMPORT_ROWS} rows")
                break
            key = (_clean("name", values.get("name")).lower(), _clean("location", values.get("location")).lower())
            if not key[0]:
                skipped += 1
                continue
            if key in known:
                skipped += 1
                continue
            try:
                ids.append(self.create(values, source="import")["id"])
            except ProspectError as exc:
                errors.append(f"Row {number}: {exc}")
                continue
            known.add(key)
            added += 1
        return {"added": added, "skipped": skipped, "errors": errors[:20], "columns": titles, "ids": ids}
