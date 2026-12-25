"""Agora's departments over HTTP: the Floor, work orders, Web Studio's sites, Outreach's drafts.

    GET    /api/company                         the floor: departments, open and recent orders
    POST   /api/company/build                   {name, + optional brief} → Web Studio builds a site (then hands off)
    POST   /api/company/orders                  {department, kind, prospect_ids?, business_names?}
    GET    /api/company/orders?department=&prospect_id=
    POST   /api/company/orders/{id}/retry | cancel | resolve
    GET    /api/company/sites
    POST   /api/company/sites/{id}/rebuild      from scratch; the current version stays until it is done
    POST   /api/company/sites/{id}/revise       {request} → change only what is asked
    GET    /api/company/sites/{id}/files        the files written, and earlier versions
    POST   /api/company/sites/{id}/open-folder  opens the folder in Explorer (on this computer)
    GET    /api/company/sites/{id}/site/{path}  the site itself (index.html, images, previews)
    GET    /api/company/drafts?status=
    PATCH  /api/company/drafts/{id}             edit subject/body
    POST   /api/company/drafts/{id}/approve | sent | discard
    GET    /api/company/settings                agency profile, auto-handoff, models, websites folder
    PUT    /api/company/settings
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import FileResponse

from backend.agora import outreach
from backend.agora.orders import DEPARTMENT_LABELS, KINDS, OrderError, save_profile
from backend.schemas import AgencyProfileIn, AssignIn, BuildIn, DraftPatch, ReviseIn

router = APIRouter(prefix="/api/company", tags=["company"])
SERVED = {".html": "text/html; charset=utf-8", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".png": "image/png", ".json": "application/json", ".txt": "text/plain; charset=utf-8"}


def _company(request: Request) -> Any:
    return request.app.state.company


def _orders_404(order_id: int) -> HTTPException:
    return HTTPException(status_code=404, detail=f"Work order {order_id} not found")


@router.get("")
async def floor(request: Request) -> dict[str, Any]:
    status = _company(request).status()
    status["kinds"] = KINDS
    status["labels"] = DEPARTMENT_LABELS
    return status


@router.post("/build", status_code=201)
async def build(body: BuildIn, request: Request) -> dict[str, Any]:
    name = " ".join(body.name.split())
    if not name:
        raise HTTPException(status_code=422, detail="Give the business name")
    return _company(request).build(name, body.model_dump(exclude={"name"}, exclude_none=True))


@router.post("/orders", status_code=201)
async def assign(body: AssignIn, request: Request) -> list[dict[str, Any]]:
    try:
        return _company(request).assign(body.department, body.kind, prospect_ids=body.prospect_ids, business_names=body.business_names)
    except OrderError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from None


@router.get("/orders")
async def orders(request: Request, department: str | None = Query(None), prospect_id: int | None = Query(None)) -> list[dict[str, Any]]:
    try:
        return _company(request).orders.list(department=department, prospect_id=prospect_id)
    except OrderError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from None


@router.post("/orders/{order_id}/{action}")
async def order_action(order_id: int, action: str, request: Request) -> dict[str, Any]:
    company = _company(request)
    act = {"retry": company.retry, "cancel": company.cancel, "resolve": company.resolve}.get(action)
    if act is None:
        raise HTTPException(status_code=404, detail=f"Unknown action {action}")
    try:
        return act(order_id)
    except KeyError:
        raise _orders_404(order_id) from None
    except OrderError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from None


# --- sites -----------------------------------------------------------------------------------------


def _site(request: Request, site_id: int) -> dict[str, Any]:
    site = _company(request).sites.get(site_id)
    if site is None:
        raise HTTPException(status_code=404, detail=f"Site {site_id} not found")
    return site


def _site_folder(request: Request, site: dict[str, Any]) -> Path:
    root = request.app.state.config.websites_dir
    folder = Path(site["folder"]).resolve()
    if folder.parent != root:
        raise HTTPException(status_code=403, detail="This site is outside the websites folder")
    return folder


@router.get("/sites")
async def sites(request: Request) -> list[dict[str, Any]]:
    company = _company(request)
    listed = company.sites.list()
    for site in listed:
        site["building"] = company.site_order(site["prospect_id"])
    return listed


def _rework(request: Request, site_id: int, change: str | None) -> dict[str, Any]:
    try:
        return _company(request).rework_site(_site(request, site_id), change)
    except OrderError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from None


@router.post("/sites/{site_id}/rebuild", status_code=201)
async def rebuild(site_id: int, request: Request) -> dict[str, Any]:
    return _rework(request, site_id, None)


@router.post("/sites/{site_id}/revise", status_code=201)
async def revise(site_id: int, body: ReviseIn, request: Request) -> dict[str, Any]:
    if not body.request.strip():
        raise HTTPException(status_code=422, detail="Say what to change")
    return _rework(request, site_id, body.request)


@router.get("/sites/{site_id}/files")
async def site_files(site_id: int, request: Request) -> dict[str, Any]:
    """What Web Studio wrote: the current version's files, and the earlier versions it kept."""
    folder = _site_folder(request, _site(request, site_id))
    versions = folder / "versions"
    return {
        "folder": str(folder),
        "files": [
            {"path": path.relative_to(folder).as_posix(), "size_bytes": path.stat().st_size, "viewable": path.suffix.lower() in SERVED}
            for path in sorted([*folder.glob("*.*"), *folder.glob("images/*")])
            if path.is_file()
        ],
        "versions": [
            {"name": v.name, "has_page": (v / "index.html").is_file()} for v in sorted(versions.iterdir(), reverse=True) if v.is_dir()
        ] if versions.is_dir() else [],
    }


@router.post("/sites/{site_id}/open-folder", status_code=204)
async def open_folder(site_id: int, request: Request) -> None:
    folder = _site_folder(request, _site(request, site_id))
    if not folder.is_dir():
        raise HTTPException(status_code=404, detail="The folder no longer exists")
    if not hasattr(os, "startfile"):
        raise HTTPException(status_code=501, detail="Opening folders works on Windows only")
    os.startfile(folder)  # type: ignore[attr-defined]  # Explorer, on this computer


@router.get("/sites/{site_id}/site/{path:path}")
async def site_file(site_id: int, path: str, request: Request) -> FileResponse:
    """The site, served from its folder so it can be opened from the browser (also on the phone)."""
    folder = _site_folder(request, _site(request, site_id))
    target = (folder / (path or "index.html")).resolve()
    if folder not in target.parents or target.suffix.lower() not in SERVED or not target.is_file():
        raise HTTPException(status_code=404, detail="Not found")
    return FileResponse(
        target,
        media_type=SERVED[target.suffix.lower()],
        # The page runs no scripts and loads nothing from elsewhere; keep it that way.
        headers={"Content-Security-Policy": "default-src 'self' data:; style-src 'unsafe-inline'; img-src 'self' data:; script-src 'none'", "Cache-Control": "no-cache"},
    )


# --- drafts ----------------------------------------------------------------------------------------


@router.get("/drafts")
async def drafts(request: Request, status: str | None = Query(None)) -> list[dict[str, Any]]:
    if status and status not in ("draft", "approved", "sent", "discarded"):
        raise HTTPException(status_code=422, detail="status must be draft, approved, sent or discarded")
    return _company(request).drafts.list(status=status)


def _draft_call(request: Request, draft_id: int, call: Any, *args: Any) -> dict[str, Any]:
    try:
        return call(_company(request), draft_id, *args)
    except KeyError:
        raise HTTPException(status_code=404, detail=f"Draft {draft_id} not found") from None
    except OrderError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from None


@router.patch("/drafts/{draft_id}")
async def edit_draft(draft_id: int, body: DraftPatch, request: Request) -> dict[str, Any]:
    return _draft_call(request, draft_id, outreach.edit, body.subject, body.body)


@router.post("/drafts/{draft_id}/{action}")
async def draft_action(draft_id: int, action: str, request: Request) -> dict[str, Any]:
    call = {"approve": outreach.approve, "sent": outreach.mark_sent, "discard": outreach.discard}.get(action)
    if call is None:
        raise HTTPException(status_code=404, detail=f"Unknown action {action}")
    return _draft_call(request, draft_id, call)


# --- settings --------------------------------------------------------------------------------------


@router.get("/settings")
async def get_settings(request: Request) -> dict[str, Any]:
    return {**_company(request).profile(), "websites_dir": str(request.app.state.config.websites_dir), "labels": DEPARTMENT_LABELS}


@router.put("/settings")
async def put_settings(body: AgencyProfileIn, request: Request) -> dict[str, Any]:
    try:
        save_profile(request.app.state.store, body.model_dump(exclude_none=True))
    except OrderError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from None
    _company(request).wake()
    return await get_settings(request)
