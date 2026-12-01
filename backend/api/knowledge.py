"""Knowledge over HTTP: index status, syncing, search, connected vaults, memories."""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

from fastapi import APIRouter, HTTPException, Query, Request, Response

from backend.schemas import KnowledgeSettingsIn, MemoryIn

router = APIRouter(prefix="/api", tags=["knowledge"])


def _knowledge(request: Request) -> Any:
    return request.app.state.knowledge


@router.get("/knowledge")
async def status(request: Request) -> dict[str, Any]:
    return _knowledge(request).status()


@router.post("/knowledge/sync")
async def sync(request: Request) -> dict[str, Any]:
    return await _knowledge(request).sync()


@router.get("/knowledge/search")
async def search(request: Request, q: str = Query(..., min_length=1, max_length=500), k: int = Query(6, ge=1, le=20)) -> list[dict[str, Any]]:
    return await _knowledge(request).search(q, k=k)


@router.put("/knowledge/settings")
async def save_settings(body: KnowledgeSettingsIn, request: Request) -> dict[str, Any]:
    vaults, names = [], set()
    for vault in body.vaults:
        path = Path(vault.path).expanduser()
        if not path.is_dir():
            raise HTTPException(status_code=422, detail=f"No folder at {vault.path}")
        name = (vault.name or path.name).strip()
        if name.lower() in names:
            raise HTTPException(status_code=422, detail=f"Two vaults are named '{name}'")
        names.add(name.lower())
        vaults.append({"name": name, "path": str(path.resolve()), "write": vault.write})
    knowledge = _knowledge(request)
    saved = knowledge.save_settings({"vaults": vaults, "auto": body.auto})
    knowledge.request_sync()
    return saved


@router.get("/knowledge/vaults/detected")
async def detected_vaults() -> list[dict[str, str]]:
    """Vaults Obsidian itself knows about on this computer (read from its own config file)."""
    config = Path(os.environ.get("APPDATA", "")) / "obsidian" / "obsidian.json"
    try:
        data = json.loads(config.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    found = []
    for entry in (data.get("vaults") or {}).values():
        path = Path(str(entry.get("path", "")))
        if path.is_dir():
            found.append({"name": path.name, "path": str(path)})
    return found


@router.get("/memories")
async def list_memories(request: Request) -> list[dict[str, Any]]:
    return _knowledge(request).memories()


@router.post("/memories", status_code=201)
async def add_memory(body: MemoryIn, request: Request) -> dict[str, Any]:
    try:
        return _knowledge(request).add_memory(body.text, origin="user")
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from None


@router.patch("/memories/{memory_id}")
async def update_memory(memory_id: int, body: MemoryIn, request: Request) -> dict[str, Any]:
    try:
        memory = _knowledge(request).update_memory(memory_id, body.text)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from None
    if memory is None:
        raise HTTPException(status_code=404, detail=f"Memory {memory_id} not found")
    return memory


@router.delete("/memories/{memory_id}", status_code=204)
async def delete_memory(memory_id: int, request: Request) -> Response:
    if not _knowledge(request).delete_memory(memory_id):
        raise HTTPException(status_code=404, detail=f"Memory {memory_id} not found")
    return Response(status_code=204)
