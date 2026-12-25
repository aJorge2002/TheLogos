"""Built-in tools.

Read-only: current_time, list_directory, read_file. Changing things (stage 3): write_file
(inside allowed folders, never deletes), run_python and run_command (see execution.py).
"""

from __future__ import annotations

import json
import os
from datetime import datetime
from pathlib import Path
from typing import Any

import anyio

from backend.praxis.execution import TIMEOUT_S, run_command, run_python
from backend.praxis.files import is_protected
from backend.praxis.tools import Tool, ToolContext, ToolError, read_on

MAX_READ_BYTES = 64_000
MAX_WRITE_CHARS = 1_000_000
WRITE_MODES = ("create", "overwrite", "append")
MAX_LIST_ENTRIES = 500
_PATH_PARAMETERS = {
    "type": "object",
    "properties": {"path": {"type": "string", "description": "Full path, or a path relative to the allowed folder"}},
    "required": ["path"],
}


async def current_time(arguments: dict[str, Any], context: ToolContext) -> str:
    now = datetime.now().astimezone()
    return json.dumps(
        {
            "iso": now.isoformat(timespec="seconds"),
            "weekday": now.strftime("%A"),
            "timezone": now.tzname() or str(now.utcoffset()),
        }
    )


def _is_empty(folder: Path) -> bool:
    try:
        with os.scandir(folder) as entries:
            return next(entries, None) is None
    except OSError:  # not readable: say nothing about it
        return False


def _list(path: Path) -> str:
    if not path.is_dir():
        raise ToolError(f"'{path}' is a file, not a folder; use read_file")
    entries = sorted(path.iterdir(), key=lambda p: (not p.is_dir(), p.name.lower()))
    visible = [entry for entry in entries if not is_protected(entry.name)]
    hidden = len(entries) - len(visible)
    lines = []
    for entry in visible[:MAX_LIST_ENTRIES]:
        if entry.is_dir():
            lines.append(f"{entry.name}/" + ("  (empty)" if _is_empty(entry) else ""))
        else:
            try:
                size = entry.stat().st_size
            except OSError:
                size = None
            lines.append(f"{entry.name}  ({size} bytes)" if size is not None else entry.name)
    header = f"{path} — {len(visible)} entries"
    if len(visible) > MAX_LIST_ENTRIES:
        header += f" (first {MAX_LIST_ENTRIES} shown)"
    if hidden:
        header += f"; {hidden} protected entries hidden"
    return "\n".join([header, *lines]) if lines else header + "\n(empty)"


async def list_directory(arguments: dict[str, Any], context: ToolContext) -> str:
    path = context.sandbox.resolve(arguments.get("path") or ".")
    return await anyio.to_thread.run_sync(_list, path)


def _read(path: Path) -> str:
    if path.is_dir():
        raise ToolError(f"'{path}' is a folder; use list_directory")
    with path.open("rb") as handle:
        data = handle.read(MAX_READ_BYTES + 1)
    if b"\x00" in data[:8192]:
        raise ToolError(f"'{path.name}' looks like a binary file; only text files can be read")
    truncated = len(data) > MAX_READ_BYTES
    text = data[:MAX_READ_BYTES].decode("utf-8-sig", errors="replace")
    if truncated:
        size = path.stat().st_size
        text += f"\n\n[… truncated: showing the first {MAX_READ_BYTES:,} of {size:,} bytes]"
    return text


async def read_file(arguments: dict[str, Any], context: ToolContext) -> str:
    path = context.sandbox.resolve(arguments["path"])
    return read_on(await anyio.to_thread.run_sync(_read, path), arguments.get("offset"))


def _write(path: Path, content: str, mode: str) -> str:
    if path.is_dir():
        raise ToolError(f"'{path}' is a folder, not a file")
    exists = path.exists()
    if exists and mode == "create":
        raise ToolError(f"'{path.name}' already exists; use mode 'overwrite' or 'append' to change it")
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a" if mode == "append" else "w", encoding="utf-8", newline="") as handle:
        handle.write(content)
    verb = {"create": "Created", "overwrite": "Replaced" if exists else "Created", "append": "Appended to"}[mode]
    return f"{verb} {path} ({len(content):,} characters written)"


async def write_file(arguments: dict[str, Any], context: ToolContext) -> str:
    mode = arguments.get("mode", "create")
    if mode not in WRITE_MODES:
        raise ToolError(f"mode must be one of: {', '.join(WRITE_MODES)}")
    content = arguments["content"]
    if len(content) > MAX_WRITE_CHARS:
        raise ToolError(f"The content is longer than {MAX_WRITE_CHARS:,} characters")
    path = context.sandbox.resolve_for_write(arguments["path"])
    return await anyio.to_thread.run_sync(_write, path, content, mode)


def _size(n: int) -> str:
    for unit in ("bytes", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            return f"{n:,.0f} {unit}" if unit == "bytes" else f"{n:,.1f} {unit}"
        n /= 1024
    return str(n)


def _describe_item(item: dict[str, Any]) -> str:
    profile = item["profile"]
    lines = [f"- {item['name']} ({item['format']}, {_size(item['size_bytes'])}) — path: {item['path']}"]
    if "columns" in profile:
        shape = f"{profile['rows']:,} rows × {profile['column_count']} columns"
        if profile.get("sheets"):
            shape += f"; sheets: {', '.join(s['name'] for s in profile['sheets'])} (profiled: {profile['sheet']})"
        lines.append(f"  {shape}")
        lines.append("  columns: " + ", ".join(f"{c['name']} ({c['type']})" for c in profile["columns"][:40]))
        if profile.get("preview"):
            lines.append("  first rows: " + " | ".join(", ".join(row) for row in profile["preview"][:3]))
    elif "pages" in profile:
        lines.append(f"  PDF, {profile['pages']} pages" + (f", title: {profile['title']}" if profile.get("title") else ""))
    elif "words" in profile:
        lines.append(f"  {profile['words']:,} words" + (f"; headings: {', '.join(profile['headings'][:10])}" if profile.get("headings") else ""))
    elif "structure" in profile:
        lines.append(f"  JSON {profile['structure']}" + (f"; keys: {', '.join(profile['keys'][:20])}" if profile.get("keys") else ""))
    return "\n".join(lines)


async def library_catalog(arguments: dict[str, Any], context: ToolContext) -> str:
    if context.library is None:
        raise ToolError("The library is not available")
    items = context.library.list()
    if not items:
        return "The Library of Alexandria is empty. The user can add files in the Library (sidebar)."
    header = (
        f"The Library of Alexandria — {len(items)} item(s). Read documents with read_file; analyse data "
        "sets with run_python (pandas is available), using the full paths below. Library files are read-only."
    )
    return "\n".join([header, *(_describe_item(item) for item in items)])


def default_tools() -> list[Tool]:
    from backend.mnemosyne.tools import knowledge_tools  # Mnemosyne and Poiesis build on Praxis
    from backend.poiesis.tools import image_tools, marketing_tools

    from backend.agora.tools import business_tools
    from backend.praxis.planner import plan_tools
    from backend.praxis.selection import selection_tools

    return _builtin_tools() + knowledge_tools() + plan_tools() + business_tools() + image_tools() + marketing_tools() + selection_tools()


def _builtin_tools() -> list[Tool]:
    return [
        Tool(
            name="current_time",
            description="Get the current local date, time, weekday and time zone.",
            parameters={"type": "object", "properties": {}},
            risk="read",
            run=current_time,
            volatile=True,
        ),
        Tool(
            name="list_directory",
            description="List the files and folders in a folder the user has allowed (without a path: the allowed folder itself).",
            parameters={"type": "object", "properties": _PATH_PARAMETERS["properties"]},
            risk="read",
            run=list_directory,
            needs_roots=True,
            untrusted_output=True,
        ),
        Tool(
            name="read_file",
            description="Read a text file (up to 64 KB) from a folder the user has allowed.",
            parameters={
                **_PATH_PARAMETERS,
                "properties": {**_PATH_PARAMETERS["properties"], "offset": {"type": "integer", "description": "Start at this character (to read on in a long one)"}},
            },
            risk="read",
            run=read_file,
            needs_roots=True,
            untrusted_output=True,
        ),
        Tool(
            name="library_catalog",
            description=(
                "List the user's Library of Alexandria: every uploaded document and data set, with its "
                "path, size, and — for data sets — columns, types and first rows."
            ),
            parameters={"type": "object", "properties": {}},
            risk="read",
            run=library_catalog,
            untrusted_output=True,  # sample rows are the user's content
        ),
        Tool(
            name="write_file",
            description=(
                "Write a text file in a folder the user has allowed. mode 'create' (default) makes a new "
                "file and fails if it exists; 'overwrite' replaces it; 'append' adds to the end. Never deletes."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "path": _PATH_PARAMETERS["properties"]["path"],
                    "content": {"type": "string", "description": "The text to write"},
                    "mode": {"type": "string", "enum": list(WRITE_MODES), "description": "create, overwrite or append"},
                },
                "required": ["path", "content"],
            },
            risk="write",
            run=write_file,
            needs_roots=True,
        ),
        Tool(
            name="run_python",
            description=(
                "Run a Python script and get its output. It runs in The Logos workspace folder, cannot read "
                "input, and stops after 60 seconds. Use print() to return results."
            ),
            parameters={
                "type": "object",
                "properties": {"code": {"type": "string", "description": "The complete Python script"}},
                "required": ["code"],
            },
            risk="execute",
            run=run_python,
            timeout_s=TIMEOUT_S + 15,  # its own limit comes first, and reports the output so far
        ),
        Tool(
            name="run_command",
            description=(
                "Run a Windows PowerShell command and get its output. It runs in The Logos workspace folder, "
                "cannot read input, and stops after 60 seconds."
            ),
            parameters={
                "type": "object",
                "properties": {"command": {"type": "string", "description": "The PowerShell command"}},
                "required": ["command"],
            },
            risk="execute",
            run=run_command,
            timeout_s=TIMEOUT_S + 15,  # its own limit comes first, and reports the output so far
        ),
    ]
