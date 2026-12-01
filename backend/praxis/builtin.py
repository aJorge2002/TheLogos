"""Built-in tools. Stage 2 ships read-only tools only: nothing here can change anything."""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from typing import Any

import anyio

from backend.praxis.files import is_protected
from backend.praxis.tools import Tool, ToolContext, ToolError

MAX_READ_BYTES = 64_000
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


def _list(path: Path) -> str:
    if not path.is_dir():
        raise ToolError(f"'{path}' is a file, not a folder; use read_file")
    entries = sorted(path.iterdir(), key=lambda p: (not p.is_dir(), p.name.lower()))
    visible = [entry for entry in entries if not is_protected(entry.name)]
    hidden = len(entries) - len(visible)
    lines = []
    for entry in visible[:MAX_LIST_ENTRIES]:
        if entry.is_dir():
            lines.append(f"{entry.name}/")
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
    path = context.sandbox.resolve(arguments["path"])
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
    return await anyio.to_thread.run_sync(_read, path)


def default_tools() -> list[Tool]:
    return [
        Tool(
            name="current_time",
            description="Get the current local date, time, weekday and time zone.",
            parameters={"type": "object", "properties": {}},
            risk="read",
            run=current_time,
        ),
        Tool(
            name="list_directory",
            description="List the files and folders in a folder the user has allowed.",
            parameters=_PATH_PARAMETERS,
            risk="read",
            run=list_directory,
            needs_roots=True,
            untrusted_output=True,
        ),
        Tool(
            name="read_file",
            description="Read a text file (up to 64 KB) from a folder the user has allowed.",
            parameters=_PATH_PARAMETERS,
            risk="read",
            run=read_file,
            needs_roots=True,
            untrusted_output=True,
        ),
    ]
