"""Praxis over HTTP: tools, permissions, approvals and the audit log."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field

from backend.api.deps import get_store
from backend.mnemosyne import Mnemosyne
from backend.praxis import Permissions, load_permissions, mode_for, offered_tools, save_permissions

router = APIRouter(prefix="/api", tags=["praxis"])


class ApprovalDecision(BaseModel):
    approve: bool
    remember: bool = False  # "Allow for this conversation"


class PermissionsOut(Permissions):
    workspace: str  # read-only: where run_python / run_command run


class PermissionsUpdate(BaseModel):
    tools_enabled: bool | None = None
    roots: list[str] | None = Field(None, max_length=20)
    tool_modes: dict[str, Literal["allow", "ask", "deny"] | None] | None = None


@router.get("/tools")
async def list_tools(request: Request, store: Mnemosyne = Depends(get_store)) -> list[dict[str, Any]]:
    permissions = load_permissions(store)
    offered = {tool.name for tool in offered_tools(request.app.state.tools, permissions)}
    return [
        {
            "name": tool.name,
            "description": tool.description,
            "risk": tool.risk,
            "mode": mode_for(tool, permissions),
            "needs_folders": tool.needs_roots,
            "offered": tool.name in offered,
        }
        for tool in request.app.state.tools
    ]


def _with_workspace(permissions: Permissions, request: Request) -> PermissionsOut:
    return PermissionsOut(**permissions.model_dump(), workspace=str(request.app.state.workspace))


@router.get("/permissions", response_model=PermissionsOut)
async def get_permissions(request: Request, store: Mnemosyne = Depends(get_store)) -> PermissionsOut:
    return _with_workspace(load_permissions(store), request)


def _normalise_root(raw: str) -> str:
    path = Path(raw.strip()).expanduser()
    if not path.is_absolute():
        raise HTTPException(status_code=422, detail=f"'{raw}' must be a full path, such as C:\\Users\\you\\Notes")
    if not path.is_dir():
        raise HTTPException(status_code=422, detail=f"'{raw}' is not an existing folder")
    resolved = path.resolve()
    if resolved == Path(resolved.anchor):
        raise HTTPException(status_code=422, detail="Allowing a whole drive is not supported; choose a folder")
    return str(resolved)


@router.patch("/permissions", response_model=PermissionsOut)
async def update_permissions(
    update: PermissionsUpdate, request: Request, store: Mnemosyne = Depends(get_store)
) -> PermissionsOut:
    current = load_permissions(store)
    data = current.model_dump()
    if update.tools_enabled is not None:
        data["tools_enabled"] = update.tools_enabled
    if update.roots is not None:
        roots: list[str] = []
        for raw in update.roots:
            root = _normalise_root(raw)
            if root.lower() not in {r.lower() for r in roots}:
                roots.append(root)
        data["roots"] = roots
    if update.tool_modes is not None:
        known = {tool.name for tool in request.app.state.tools}
        unknown = sorted(set(update.tool_modes) - known)
        if unknown:
            raise HTTPException(status_code=422, detail=f"Unknown tool: {', '.join(unknown)}")
        modes = dict(data["tool_modes"])
        for name, mode in update.tool_modes.items():
            if mode is None:
                modes.pop(name, None)  # back to the default for its risk level
            else:
                modes[name] = mode
        data["tool_modes"] = modes
    permissions = Permissions.model_validate(data)
    save_permissions(store, permissions)
    return _with_workspace(permissions, request)


@router.get("/approvals")
async def pending_approvals(request: Request) -> list[dict[str, Any]]:
    return request.app.state.broker.pending()


@router.post("/approvals/{approval_id}")
async def decide_approval(approval_id: str, body: ApprovalDecision, request: Request) -> dict[str, Any]:
    broker = request.app.state.broker
    pending = next((a for a in broker.pending() if a["id"] == approval_id), None)
    if pending is None or not broker.resolve(approval_id, approve=body.approve, remember=body.remember):
        raise HTTPException(status_code=404, detail="This approval is no longer pending")
    remembered = body.approve and body.remember and pending["kind"] == "rule"
    return {"id": approval_id, "approved": body.approve, "remembered": remembered}


@router.get("/audit")
async def audit_log(
    store: Mnemosyne = Depends(get_store),
    limit: int = Query(100, ge=1, le=500),
    before_id: int | None = Query(None, ge=1),
) -> list[dict[str, Any]]:
    return store.list_audit(limit=limit, before_id=before_id)
