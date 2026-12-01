"""Agora over HTTP: today's overview, the daily briefing, prospects and customers.

    GET    /api/business/today          follow-ups due, pipeline, latest briefing, plans needing you
    POST   /api/business/briefing       set up the daily briefing (a plan, proposed for approval)
    GET    /api/prospects?q=&stage=&due=&without_website=
    POST   /api/prospects               add
    POST   /api/prospects/import        CSV text as the request body
    GET    /api/prospects/{id}          with its activity log
    PATCH  /api/prospects/{id}          change fields (and/or add a note)
    DELETE /api/prospects/{id}          (the interface asks for confirmation first)
"""

from __future__ import annotations

from datetime import date
from typing import Any

from fastapi import APIRouter, HTTPException, Query, Request, Response

from backend.agora.prospects import STAGE_LABELS, ProspectError
from backend.agora.tools import BRIEFING_SCHEDULE, BRIEFING_STEPS, BRIEFING_TITLE
from backend.praxis.planner import parse_schedule
from backend.schemas import ProspectIn, ProspectPatch

router = APIRouter(prefix="/api", tags=["business"])
MAX_IMPORT_BYTES = 2 * 1024 * 1024


def _prospects(request: Request) -> Any:
    return request.app.state.prospects


def _briefing(request: Request) -> dict[str, Any] | None:
    plans = request.app.state.plans
    with request.app.state.store._connect() as conn:
        row = conn.execute(
            "SELECT id FROM plans WHERE kind = 'briefing' AND status != 'rejected' ORDER BY id DESC LIMIT 1"
        ).fetchone()
    return plans.get(row[0]) if row else None


@router.get("/business/today")
async def today(request: Request) -> dict[str, Any]:
    prospects = _prospects(request)
    briefing = _briefing(request)
    latest = None
    if briefing and briefing["steps"] and briefing["steps"][-1]["result"]:
        latest = {"text": briefing["steps"][-1]["result"], "at": briefing["steps"][-1]["finished_at"]}
    plans = request.app.state.plans.list()
    return {
        "date": date.today().isoformat(),
        "due": prospects.list(due=True, limit=50),
        "replied": prospects.list(stage="replied", limit=50),
        "pipeline": prospects.pipeline(),
        "stages": STAGE_LABELS,
        "total": prospects.count(),
        "briefing": None if briefing is None else {"plan": briefing, "latest": latest},
        "plans_attention": sum(1 for p in plans if p["status"] in ("proposed", "waiting")),
        "company": _company_today(request),
    }


def _company_today(request: Request) -> dict[str, Any] | None:
    company = getattr(request.app.state, "company", None)
    if company is None:
        return None
    status = company.status()
    return {
        "departments": [{k: d[k] for k in ("key", "label", "counts", "working_on")} for d in status["departments"]],
        "waiting_owner": status["waiting_owner"],
        "failed": status["failed"],
        "drafts_waiting": status["drafts_waiting"],
    }


@router.post("/business/briefing", status_code=201)
async def set_up_briefing(request: Request) -> dict[str, Any]:
    """The daily briefing is a plan like any other: proposed here, approved (and adjustable) by
    the user in the Plans window. Only one exists at a time."""
    existing = _briefing(request)
    if existing is not None:
        return existing
    plan = request.app.state.plans.create(
        BRIEFING_TITLE,
        "Start each working day knowing what matters: follow-ups due, open tasks from my notes, and the next actions.",
        BRIEFING_STEPS,
        parse_schedule(BRIEFING_SCHEDULE),
        kind="briefing",
    )
    return plan


@router.get("/prospects")
async def list_prospects(
    request: Request,
    q: str = Query("", max_length=200),
    stage: str | None = Query(None),
    due: bool = False,
    without_website: bool = False,
) -> list[dict[str, Any]]:
    try:
        return _prospects(request).list(query=q, stage=stage, due=due, without_website=without_website)
    except ProspectError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from None


@router.post("/prospects", status_code=201)
async def add_prospect(body: ProspectIn, request: Request) -> dict[str, Any]:
    try:
        return _prospects(request).create(body.model_dump(exclude_none=True))
    except ProspectError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from None


@router.post("/prospects/import")
async def import_prospects(request: Request) -> dict[str, Any]:
    raw = await request.body()
    if len(raw) > MAX_IMPORT_BYTES:
        raise HTTPException(status_code=413, detail="The CSV is larger than 2 MB")
    text = None
    for encoding in ("utf-8-sig", "cp1252"):
        try:
            text = raw.decode(encoding)
            break
        except UnicodeDecodeError:
            continue
    if not text or not text.strip():
        raise HTTPException(status_code=422, detail="The CSV is empty")
    try:
        return _prospects(request).import_csv(text)
    except ProspectError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from None


@router.get("/prospects/{prospect_id}")
async def get_prospect(prospect_id: int, request: Request) -> dict[str, Any]:
    prospect = _prospects(request).get(prospect_id, events=True)
    if prospect is None:
        raise HTTPException(status_code=404, detail=f"Prospect {prospect_id} not found")
    return prospect


@router.patch("/prospects/{prospect_id}")
async def update_prospect(prospect_id: int, body: ProspectPatch, request: Request) -> dict[str, Any]:
    changes = body.model_dump(exclude_unset=True)
    note = changes.pop("note", None) or ""
    try:
        _prospects(request).update(prospect_id, changes, note=note)
    except KeyError:
        raise HTTPException(status_code=404, detail=f"Prospect {prospect_id} not found") from None
    except ProspectError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from None
    return _prospects(request).get(prospect_id, events=True)


@router.delete("/prospects/{prospect_id}", status_code=204)
async def delete_prospect(prospect_id: int, request: Request) -> Response:
    if not _prospects(request).delete(prospect_id):
        raise HTTPException(status_code=404, detail=f"Prospect {prospect_id} not found")
    return Response(status_code=204)
