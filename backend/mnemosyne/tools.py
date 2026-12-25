"""Knowledge tools for the model: search what the user knows, remember facts, Obsidian notes.

All of them run through Praxis like every other tool. Reading is allowed by default; remembering
something and writing a note change what persists, so they ask (risk "write"). Notes can only be
written inside the vault's ``Logos`` folder, and only when the user enabled writing for that vault.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import anyio

from backend.mnemosyne.knowledge import citation, passages_prompt
from backend.praxis.tools import Tool, ToolContext, ToolError, read_on

LOGOS_FOLDER = "Logos"
MAX_NOTE_CHARS = 64_000


def _knowledge(context: ToolContext) -> Any:
    if context.knowledge is None:
        raise ToolError("Knowledge is not available")
    return context.knowledge


def _vault(context: ToolContext, name: Any) -> dict[str, Any]:
    vaults = _knowledge(context).settings()["vaults"]
    if not vaults:
        raise ToolError("No Obsidian vault is connected (Settings → Knowledge)")
    if not name:
        return vaults[0]
    found = next((v for v in vaults if v["name"].lower() == str(name).lower()), None)
    if found is None:
        raise ToolError(f"No vault named '{name}'. Connected: {', '.join(v['name'] for v in vaults)}")
    return found


def _inside(root: Path, relative: str) -> Path:
    """Resolve a note path inside a folder; refuse anything that would leave it."""
    relative = str(relative).strip().replace("\\", "/").lstrip("/")
    if not relative or Path(relative).is_absolute() or ".." in Path(relative).parts:
        raise ToolError("Give a path inside the vault, like 'Projects/Plan.md'")
    root = root.resolve()
    path = (root / relative).resolve()
    if path != root and root not in path.parents:
        raise ToolError("That path leads outside the vault")
    return path


async def search_knowledge(arguments: dict[str, Any], context: ToolContext) -> str:
    knowledge = _knowledge(context)
    k = max(1, min(int(arguments.get("limit", 5)), 10))
    found = await knowledge.search(str(arguments["query"]), k=k, vault_only=arguments.get("scope") == "notes")
    if not found:
        return "Nothing in the Library or the notes matches that. Say so rather than guessing."
    cited = context.citations if context.citations is not None else []
    first = len(cited) + 1
    cited.extend(citation(p, first + i) for i, p in enumerate(found))
    return passages_prompt(found, first_number=first)


async def remember(arguments: dict[str, Any], context: ToolContext) -> str:
    try:
        memory = _knowledge(context).add_memory(str(arguments["fact"]), origin="model")
    except ValueError as exc:
        raise ToolError(str(exc)) from None
    return f"Remembered (memory {memory['id']}): {memory['text']}"


async def list_notes(arguments: dict[str, Any], context: ToolContext) -> str:
    vault = _vault(context, arguments.get("vault"))
    root = Path(vault["path"])
    folder = _inside(root, arguments["folder"]) if arguments.get("folder") else root.resolve()
    if not folder.is_dir():
        raise ToolError(f"No folder '{arguments.get('folder')}' in {vault['name']}")
    base = root.resolve()

    def found() -> list[str]:
        relative = (p.relative_to(base) for p in sorted(folder.rglob("*.md")))
        return [p.as_posix() for p in relative if not any(part.startswith(".") for part in p.parts)]

    notes = await anyio.to_thread.run_sync(found)  # a large vault must not hold up other replies
    shown = notes[:200]
    more = f"\n… and {len(notes) - 200} more" if len(notes) > 200 else ""
    return f"Notes in {vault['name']} ({len(notes)}):\n" + "\n".join(shown) + more


async def read_note(arguments: dict[str, Any], context: ToolContext) -> str:
    vault = _vault(context, arguments.get("vault"))
    path = _inside(Path(vault["path"]), arguments["path"])
    if path.suffix.lower() != ".md":
        path = path.with_suffix(".md") if not path.suffix else path
    if not path.is_file():
        raise ToolError(f"No note '{arguments['path']}' in {vault['name']}; use list_notes or search_knowledge")
    text = read_on(await anyio.to_thread.run_sync(lambda: path.read_text(encoding="utf-8", errors="replace")), arguments.get("offset"))
    clipped = text[:MAX_NOTE_CHARS] + ("\n[… note truncated]" if len(text) > MAX_NOTE_CHARS else "")
    return f"Note {vault['name']}/{path.relative_to(Path(vault['path']).resolve()).as_posix()}:\n\n{clipped}"


async def write_note(arguments: dict[str, Any], context: ToolContext) -> str:
    knowledge = _knowledge(context)
    vault = _vault(context, arguments.get("vault"))
    if not vault["write"]:
        raise ToolError(f"Writing to {vault['name']} is turned off (Settings → Knowledge)")
    folder = (Path(vault["path"]) / LOGOS_FOLDER).resolve()
    relative = str(arguments["path"]).replace("\\", "/").lstrip("/")
    if relative.lower().startswith(LOGOS_FOLDER.lower() + "/"):
        relative = relative[len(LOGOS_FOLDER) + 1 :]
    path = _inside(folder, relative)
    if path.suffix.lower() != ".md":
        path = path.with_name(path.name + ".md")
    content = str(arguments["content"])
    if len(content) > MAX_NOTE_CHARS:
        raise ToolError(f"A note can be at most {MAX_NOTE_CHARS:,} characters")
    mode = arguments.get("mode", "create")
    if mode not in ("create", "append", "replace"):
        raise ToolError("mode must be create, append or replace")
    if mode == "create" and path.exists():
        raise ToolError(f"'{relative}' already exists; use mode append or replace")
    path.parent.mkdir(parents=True, exist_ok=True)
    if mode == "append" and path.exists():
        with path.open("a", encoding="utf-8") as handle:
            handle.write(("" if content.startswith("\n") else "\n\n") + content)
    else:
        path.write_text(content, encoding="utf-8")
    await knowledge.sync()  # the new note becomes searchable right away
    shown = path.relative_to(Path(vault["path"]).resolve()).as_posix()
    return f"{'Appended to' if mode == 'append' else 'Wrote'} {vault['name']}/{shown}"


def knowledge_tools() -> list[Tool]:
    return [
        Tool(
            name="search_knowledge",
            description=(
                "Search the user's own knowledge: documents in the Library and notes in their Obsidian vault. "
                "Use it whenever the answer may be in their files or notes (their business, projects, decisions, "
                "prices, people). Cite results by their number, like [1]."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "query": {"type": "string", "description": "What to look for, in plain words"},
                    "scope": {"type": "string", "enum": ["all", "notes"], "description": "all (default) or only Obsidian notes"},
                    "limit": {"type": "integer", "description": "How many passages (default 5, at most 10)"},
                },
                "required": ["query"],
            },
            risk="read",
            run=search_knowledge,
            needs="knowledge",
            untrusted_output=True,  # documents can contain text written by anyone
        ),
        Tool(
            name="remember",
            description=(
                "Save a lasting fact about the user or their work so it is known in future chats (the user approves "
                "each one). Only for durable facts they want kept, e.g. 'My business is called Solwise'."
            ),
            parameters={
                "type": "object",
                "properties": {"fact": {"type": "string", "description": "One short, self-contained fact"}},
                "required": ["fact"],
            },
            risk="write",
            run=remember,
        ),
        Tool(
            name="list_notes",
            description="List the notes in the user's Obsidian vault, or in one folder of it.",
            parameters={
                "type": "object",
                "properties": {
                    "folder": {"type": "string", "description": "Folder inside the vault, e.g. 'Projects' (optional)"},
                    "vault": {"type": "string", "description": "Vault name (optional; the first connected vault by default)"},
                },
            },
            risk="read",
            run=list_notes,
            needs="vault",
        ),
        Tool(
            name="read_note",
            description="Read one note from the user's Obsidian vault, by its path inside the vault.",
            parameters={
                "type": "object",
                "properties": {
                    "path": {"type": "string", "description": "Path inside the vault, e.g. 'Projects/Garage.md'"},
                    "offset": {"type": "integer", "description": "Start at this character (to read on in a long one)"},
                    "vault": {"type": "string", "description": "Vault name (optional)"},
                },
                "required": ["path"],
            },
            risk="read",
            run=read_note,
            needs="vault",
            untrusted_output=True,
        ),
        Tool(
            name="write_note",
            description=(
                "Write a Markdown note into the 'Logos' folder of the user's Obsidian vault (the only place you may "
                "write; the user approves each write). Paths are relative to that folder, e.g. 'Plans/Week 49.md'."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "path": {"type": "string", "description": "Path inside the Logos folder"},
                    "content": {"type": "string", "description": "The note, in Markdown"},
                    "mode": {"type": "string", "enum": ["create", "append", "replace"], "description": "create (default), append or replace"},
                    "vault": {"type": "string", "description": "Vault name (optional)"},
                },
                "required": ["path", "content"],
            },
            risk="write",
            run=write_note,
            needs="vault_write",
        ),
    ]
