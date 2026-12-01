"""The Library of Alexandria: everything the user has uploaded to The Logos.

Files are stored in ``data/library`` under generated names and catalogued in SQLite with a
*profile* — for data sets: columns, types, row count, simple statistics and sample rows; for
documents: size, headings and opening text. The profile lets a model understand an item
without reading all of it. Uploads stream to disk (no size is held in memory), are
de-duplicated by content hash, and are rejected cleanly (nothing left behind) when too large,
of an unsupported type, or unreadable.
"""

from __future__ import annotations

import hashlib
import json
import re
import secrets
from pathlib import Path
from typing import Any, AsyncIterator

import anyio

MAX_BYTES = 50 * 1024 * 1024
PREVIEW_ROWS = 5
PREVIEW_CHARS = 1500
CELL_CHARS = 80

# extension → (kind, format)
FORMATS: dict[str, tuple[str, str]] = {
    ".csv": ("dataset", "csv"),
    ".tsv": ("dataset", "tsv"),
    ".xlsx": ("dataset", "xlsx"),
    ".json": ("dataset", "json"),
    ".jsonl": ("dataset", "jsonl"),
    ".ndjson": ("dataset", "jsonl"),
    ".txt": ("document", "text"),
    ".md": ("document", "markdown"),
    ".markdown": ("document", "markdown"),
    ".pdf": ("document", "pdf"),
    ".png": ("image", "png"),
    ".jpg": ("image", "jpeg"),
    ".jpeg": ("image", "jpeg"),
    ".webp": ("image", "webp"),
    ".ttf": ("font", "ttf"),
    ".otf": ("font", "otf"),
}
MEDIA_TYPES = {
    "png": "image/png", "jpeg": "image/jpeg", "webp": "image/webp", "pdf": "application/pdf",
    "csv": "text/csv", "tsv": "text/tab-separated-values", "json": "application/json",
    "jsonl": "application/x-ndjson", "text": "text/plain", "markdown": "text/markdown",
    "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    "ttf": "font/ttf", "otf": "font/otf",
}
MAX_IMAGE_PIXELS = 64_000_000  # refuses decompression bombs
_HINTS = {
    ".xls": "Save it as .xlsx (Excel → Save As) and upload that instead.",
    ".gif": "Convert it to PNG or WebP first.",
    ".svg": "Export it as PNG first (SVG files can carry scripts).",
    ".heic": "Export it as JPEG first.",
}


class LibraryError(Exception):
    def __init__(self, message: str, status_code: int = 422) -> None:
        super().__init__(message)
        self.status_code = status_code


def classify(name: str) -> tuple[str, str]:
    suffix = Path(name).suffix.lower()
    if suffix in FORMATS:
        return FORMATS[suffix]
    supported = ", ".join(sorted(FORMATS))
    hint = _HINTS.get(suffix, f"Supported: {supported}.")
    raise LibraryError(f"'{name}' is not supported. {hint}", status_code=415)


def clean_name(raw: str) -> str:
    """The file name alone (no folders), safe to store."""
    name = re.split(r"[\\/]", raw.strip())[-1].strip().strip(".")
    name = re.sub(r"[^\w.\- ()]+", "_", name)[:150]
    if not name:
        raise LibraryError("The file needs a name")
    return name


# --- profiling ------------------------------------------------------------------------------


def _cell(value: Any) -> str:
    if value is None:
        return ""
    try:
        import pandas as pd

        if pd.isna(value):
            return ""
    except (TypeError, ValueError):
        pass
    text = str(value)
    return text if len(text) <= CELL_CHARS else text[: CELL_CHARS - 1] + "…"


def _profile_frame(frame: Any) -> dict[str, Any]:
    import pandas as pd
    from pandas.api import types as ptypes

    columns = []
    for name in frame.columns:
        series = frame[name]
        non_null = series.dropna()
        if ptypes.is_bool_dtype(series):
            kind = "boolean"
        elif ptypes.is_integer_dtype(series) or (
            ptypes.is_float_dtype(series) and len(non_null) and (non_null % 1 == 0).all()
        ):
            kind = "integer"
        elif ptypes.is_numeric_dtype(series):
            kind = "number"
        elif ptypes.is_datetime64_any_dtype(series):
            kind = "date"
        elif len(non_null) == 0:
            kind = "empty"
        else:
            kind = "text"
        column: dict[str, Any] = {
            "name": str(name),
            "type": kind,
            "missing": int(series.isna().sum()),
            "examples": [_cell(v) for v in non_null.unique()[:3]],
        }
        if kind in ("integer", "number") and len(non_null):
            column.update(
                min=float(non_null.min()), max=float(non_null.max()), mean=round(float(non_null.mean()), 4)
            )
        columns.append(column)
    preview = [[_cell(v) for v in row] for row in frame.head(PREVIEW_ROWS).itertuples(index=False)]
    del pd
    return {"rows": int(len(frame)), "column_count": len(columns), "columns": columns, "preview": preview}


def _read_text(path: Path) -> tuple[str, str]:
    data = path.read_bytes()
    for encoding in ("utf-8-sig", "cp1252"):
        try:
            return data.decode(encoding), "utf-8" if encoding == "utf-8-sig" else encoding
        except UnicodeDecodeError:
            continue
    return data.decode("utf-8", errors="replace"), "utf-8 (with replacements)"


def _profile_delimited(path: Path, separator: str | None) -> dict[str, Any]:
    import io

    import pandas as pd

    text, encoding = _read_text(path)
    try:
        frame = pd.read_csv(io.StringIO(text), sep=separator, engine="python")
    except Exception as exc:  # pandas raises several parser error types
        raise LibraryError(f"Could not read '{path.name}' as a table: {exc}") from None
    profile = _profile_frame(frame)
    profile["encoding"] = encoding
    return profile


def _profile_excel(path: Path) -> dict[str, Any]:
    import pandas as pd

    try:
        sheets = pd.read_excel(path, sheet_name=None)
    except Exception as exc:
        raise LibraryError(f"Could not read '{path.name}' as an Excel workbook: {exc}") from None
    if not sheets:
        raise LibraryError(f"'{path.name}' has no sheets")
    first_name, first = next(iter(sheets.items()))
    profile = _profile_frame(first)
    profile["sheet"] = str(first_name)
    profile["sheets"] = [{"name": str(n), "rows": int(len(f)), "columns": int(len(f.columns))} for n, f in sheets.items()]
    return profile


def _profile_json(path: Path, lines: bool) -> dict[str, Any]:
    import pandas as pd

    text, _ = _read_text(path)
    try:
        data = [json.loads(line) for line in text.splitlines() if line.strip()] if lines else json.loads(text)
    except ValueError as exc:
        raise LibraryError(f"'{path.name}' is not valid JSON: {exc}") from None
    if isinstance(data, list) and data and all(isinstance(item, dict) for item in data[:1000]):
        return {"structure": "records", **_profile_frame(pd.json_normalize(data, max_level=0))}
    if isinstance(data, list):
        return {"structure": "list", "items": len(data), "preview": json.dumps(data[:5], ensure_ascii=False)[:PREVIEW_CHARS]}
    if isinstance(data, dict):
        return {
            "structure": "object",
            "keys": [str(k) for k in list(data)[:100]],
            "preview": json.dumps(data, ensure_ascii=False, indent=1)[:PREVIEW_CHARS],
        }
    return {"structure": type(data).__name__, "preview": json.dumps(data)[:PREVIEW_CHARS]}


def _profile_document(path: Path, markdown: bool) -> dict[str, Any]:
    text, encoding = _read_text(path)
    profile: dict[str, Any] = {
        "lines": text.count("\n") + (1 if text and not text.endswith("\n") else 0),
        "words": len(text.split()),
        "characters": len(text),
        "encoding": encoding,
        "preview": text[:PREVIEW_CHARS],
    }
    if markdown:
        profile["headings"] = [
            line.lstrip("#").strip() for line in text.splitlines() if re.match(r"^#{1,6}\s", line)
        ][:50]
    return profile


def _profile_pdf(path: Path) -> dict[str, Any]:
    from pypdf import PdfReader
    from pypdf.errors import PdfReadError

    try:
        reader = PdfReader(path)
        if reader.is_encrypted:
            raise LibraryError(f"'{path.name}' is password-protected")
        pages = len(reader.pages)
        text = ""
        for page in reader.pages[:5]:
            text += (page.extract_text() or "") + "\n"
            if len(text) > PREVIEW_CHARS:
                break
        title = (reader.metadata.title if reader.metadata else None) or None
    except LibraryError:
        raise
    except (PdfReadError, OSError, ValueError) as exc:
        raise LibraryError(f"Could not read '{path.name}' as a PDF: {exc}") from None
    return {"pages": pages, "title": title, "preview": text.strip()[:PREVIEW_CHARS]}


def _profile_image(path: Path) -> dict[str, Any]:
    from PIL import Image, UnidentifiedImageError

    Image.MAX_IMAGE_PIXELS = MAX_IMAGE_PIXELS
    try:
        with Image.open(path) as image:
            image.verify()  # structural check without decoding everything
        with Image.open(path) as image:
            width, height = image.size
            return {
                "width": width,
                "height": height,
                "mode": image.mode,
                "has_alpha": "A" in image.getbands(),
            }
    except Image.DecompressionBombError:
        raise LibraryError(f"'{path.name}' is too large to open safely") from None
    except (UnidentifiedImageError, OSError, SyntaxError) as exc:
        raise LibraryError(f"'{path.name}' is not a readable image: {exc}") from None


def _profile_font(path: Path) -> dict[str, Any]:
    from PIL import ImageFont

    try:
        family, style = ImageFont.truetype(str(path), 24).getname()
    except OSError as exc:
        raise LibraryError(f"'{path.name}' is not a readable font: {exc}") from None
    return {"family": family, "style": style}


def profile_file(path: Path, fmt: str) -> dict[str, Any]:
    """Describe a file so that a person or a model can understand it at a glance."""
    if fmt == "csv":
        profile = _profile_delimited(path, None)  # separator sniffed: , ; | or tab
    elif fmt == "tsv":
        profile = _profile_delimited(path, "\t")
    elif fmt == "xlsx":
        profile = _profile_excel(path)
    elif fmt in ("json", "jsonl"):
        profile = _profile_json(path, lines=fmt == "jsonl")
    elif fmt in ("text", "markdown"):
        profile = _profile_document(path, markdown=fmt == "markdown")
    elif fmt == "pdf":
        profile = _profile_pdf(path)
    elif fmt in ("png", "jpeg", "webp"):
        profile = _profile_image(path)
    elif fmt in ("ttf", "otf"):
        profile = _profile_font(path)
    else:
        raise LibraryError(f"Unknown format {fmt}")
    return {"format": fmt, **profile}


# --- the library -------------------------------------------------------------------------------


class Library:
    def __init__(self, store: Any, folder: Path) -> None:
        self.store = store
        self.folder = Path(folder).resolve()
        self.folder.mkdir(parents=True, exist_ok=True)

    def path_of(self, item: dict[str, Any]) -> Path:
        return self.folder / item["stored_name"]

    def describe(self, item: dict[str, Any]) -> dict[str, Any]:
        return {**item, "path": str(self.path_of(item))}

    @staticmethod
    def attachment(item: dict[str, Any]) -> dict[str, Any]:
        """The compact reference stored on messages."""
        return {"id": item["id"], "name": item["name"], "kind": item["kind"], "format": item["format"]}

    def image_base64(self, item: dict[str, Any], max_side: int = 1024) -> str:
        """The image, downscaled to fit max_side, as base64 PNG — for models that can see."""
        import base64
        import io

        from PIL import Image

        with Image.open(self.path_of(item)) as image:
            image = image.convert("RGBA" if "A" in image.getbands() else "RGB")
            image.thumbnail((max_side, max_side))
            buffer = io.BytesIO()
            image.save(buffer, "PNG")
        return base64.b64encode(buffer.getvalue()).decode("ascii")

    def add_generated(self, source: Path, name: str, meta: dict[str, Any]) -> dict[str, Any]:
        """Store a file The Logos made (an image, a chart) as a library item."""
        name = clean_name(name)
        kind, fmt = classify(name)
        data = Path(source).read_bytes()
        digest = hashlib.sha256(data).hexdigest()
        existing = self.store.find_library_item(digest)
        if existing:
            return self.describe(existing)
        profile = profile_file(Path(source), fmt)
        stored_name = f"{secrets.token_hex(6)}-{name}"
        (self.folder / stored_name).write_bytes(data)
        item = self.store.add_library_item(
            name=name, stored_name=stored_name, kind=kind, fmt=fmt, size_bytes=len(data),
            sha256=digest, profile=profile, origin="generated", meta=meta,
        )
        return self.describe(item)

    async def add(self, raw_name: str, chunks: AsyncIterator[bytes]) -> tuple[dict[str, Any], bool]:
        """Store an upload. Returns (item, created); an identical file returns the existing item."""
        name = clean_name(raw_name)
        kind, fmt = classify(name)
        token = secrets.token_hex(6)
        incoming = self.folder / f".incoming-{token}"
        digest = hashlib.sha256()
        size = 0
        try:
            with incoming.open("wb") as handle:
                async for chunk in chunks:
                    size += len(chunk)
                    if size > MAX_BYTES:
                        raise LibraryError(
                            f"'{name}' is larger than the {MAX_BYTES // (1024 * 1024)} MB limit", status_code=413
                        )
                    digest.update(chunk)
                    handle.write(chunk)
            if size == 0:
                raise LibraryError(f"'{name}' is empty")
            existing = self.store.find_library_item(digest.hexdigest())
            if existing:
                return self.describe(existing), False
            profile = await anyio.to_thread.run_sync(profile_file, incoming, fmt)
            stored_name = f"{token}-{name}"
            incoming.replace(self.folder / stored_name)
        finally:
            incoming.unlink(missing_ok=True)

        item = self.store.add_library_item(
            name=name, stored_name=stored_name, kind=kind, fmt=fmt, size_bytes=size, sha256=digest.hexdigest(), profile=profile
        )
        return self.describe(item), True

    def list(self) -> list[dict[str, Any]]:
        return [self.describe(item) for item in self.store.list_library()]

    def get(self, item_id: int) -> dict[str, Any] | None:
        item = self.store.get_library_item(item_id)
        return self.describe(item) if item else None

    def delete(self, item_id: int) -> bool:
        item = self.store.get_library_item(item_id)
        if item is None:
            return False
        self.store.delete_library_item(item_id)
        self.path_of(item).unlink(missing_ok=True)
        return True
