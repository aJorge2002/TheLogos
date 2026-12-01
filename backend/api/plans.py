"""Plans over HTTP: review, edit, approve, run, pause, resume, cancel, delete.

    GET    /api/plans                  all plans, newest first, with their steps
    GET    /api/plans/{id}
    PUT    /api/plans/{id}             edit title, goal, steps, schedule (not while it runs)
    POST   /api/plans/{id}/approve     run now (or at its next scheduled time)
    POST   /api/plans/{id}/reject
    POST   /api/plans/{id}/run         run again now
    POST   /api/plans/{id}/pause       stop after the current step
    POST   /api/plans/{id}/resume
    POST   /api/plans/{id}/cancel      stop now
    DELETE /api/plans/{id}             (the interface asks for confirmation first)
"""

from __future__ import annotations

from typing import Any, Callable

from fastapi import APIRouter, HTTPException, Request, Response

from backend.praxis.planner import ACTIVE, parse_schedule
from backend.schemas import PlanIn

router = APIRouter(prefix="/api/plans", tags=["plans"])


def _plans(request: Request) -> Any:
    return request.app.state.plans


def _act(request: Request, plan_id: int, action: Callable[[int], dict[str, Any]]) -> dict[str, Any]:
    try:
        plan = action(plan_id)
    except KeyError:
        raise HTTPException(status_code=404, detail=f"Plan {plan_id} not found") from None
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from None
    request.app.state.plan_runner.wake()
    return plan


@router.get("")
async def list_plans(request: Request) -> list[dict[str, Any]]:
    return _plans(request).list()


@router.get("/{plan_id}")
async def get_plan(plan_id: int, request: Request) -> dict[str, Any]:
    plan = _plans(request).get(plan_id)
    if plan is None:
        raise HTTPException(status_code=404, detail=f"Plan {plan_id} not found")
    return plan


@router.put("/{plan_id}")
async def edit_plan(plan_id: int, body: PlanIn, request: Request) -> dict[str, Any]:
    try:
        schedule = parse_schedule(body.schedule)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from None
    steps = [step.model_dump() for step in body.steps]
    return _act(
        request,
        plan_id,
        lambda i: _plans(request).edit(
            i, title=body.title, goal=body.goal, steps=steps, schedule=schedule, provider=body.provider, model=body.model
        ),
    )


@router.post("/{plan_id}/approve")
async def approve(plan_id: int, request: Request) -> dict[str, Any]:
    return _act(request, plan_id, _plans(request).approve)


@router.post("/{plan_id}/reject")
async def reject(plan_id: int, request: Request) -> dict[str, Any]:
    def do(i: int) -> dict[str, Any]:
        plan = _plans(request)._require(i)
        if plan["status"] != "proposed":
            raise ValueError("Only a proposed plan can be rejected")
        _plans(request).set_status(i, "rejected")
        return _plans(request)._require(i)

    return _act(request, plan_id, do)


@router.post("/{plan_id}/run")
async def run_now(plan_id: int, request: Request) -> dict[str, Any]:
    return _act(request, plan_id, _plans(request).run_now)


@router.post("/{plan_id}/pause")
async def pause(plan_id: int, request: Request) -> dict[str, Any]:
    return _act(request, plan_id, _plans(request).pause)


@router.post("/{plan_id}/resume")
async def resume(plan_id: int, request: Request) -> dict[str, Any]:
    return _act(request, plan_id, _plans(request).resume)


@router.post("/{plan_id}/cancel")
async def cancel(plan_id: int, request: Request) -> dict[str, Any]:
    def do(i: int) -> dict[str, Any]:
        plan = _plans(request)._require(i)
        if plan["status"] not in (*ACTIVE, "approved", "paused"):
            raise ValueError(f"A {plan['status']} plan cannot be cancelled")
        _plans(request).set_status(i, "cancelled", next_run_at=None)
        request.app.state.plan_runner.cancel_current(i)
        return _plans(request)._require(i)

    return _act(request, plan_id, do)


@router.delete("/{plan_id}", status_code=204)
async def delete(plan_id: int, request: Request) -> Response:
    plan = _plans(request).get(plan_id)
    if plan is None:
        raise HTTPException(status_code=404, detail=f"Plan {plan_id} not found")
    if plan["status"] in ACTIVE:
        raise HTTPException(status_code=409, detail="Cancel the plan before deleting it")
    _plans(request).delete(plan_id)
    return Response(status_code=204)
