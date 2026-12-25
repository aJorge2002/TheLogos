"""Plans: multi-step work the model proposes and the user approves, run step by step.

    model proposes (propose_plan) → user reviews/edits → approves → runner works through the
    steps in the plan's own conversation → each result is saved → done (or, on a schedule,
    waits for its next run).

Every step is an ordinary agent turn (backend/api/chat.py ``begin_turn``): same memories,
knowledge, tools, permission policy, approvals and audit as a chat. Nothing a step does escapes
Praxis. Because plans run unattended, their approvals wait up to 12 hours (they appear in the
Plans view and in the plan's conversation) before counting as denied.

Resumable: step state is in SQLite. If the server stops mid-step, the interrupted step runs again
when it starts (``recover``); finished steps are never repeated. Schedules run while The Logos is
open; a run missed while it was closed happens once, on the next start.
"""

from __future__ import annotations

import asyncio
import json
import logging
import re
from datetime import datetime, timedelta, timezone
from typing import Any

import anyio

from backend.praxis.tools import Tool, ToolContext, ToolError

log = logging.getLogger("logos.plans")

PLAN_APPROVAL_TIMEOUT_S = 12 * 3600
MAX_STEPS = 12
RESULT_IN_PROMPT = 2000
DAYS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]
ACTIVE = ("running", "waiting")
# Columns status updates may set: names are code constants, values are always bound parameters.
_PLAN_FIELDS = {"next_run_at", "runs", "last_run_at", "conversation_id", "error"}
_STEP_FIELDS = {"result", "error", "started_at", "finished_at"}
EDITABLE = ("proposed", "paused", "done", "failed", "cancelled")


# --- schedules ------------------------------------------------------------------------------------


def parse_schedule(text: str | None) -> dict[str, Any] | None:
    """'daily 08:00', 'weekdays 07:30', 'weekly monday 09:00', 'every 4 hours'; empty/'once' → None."""
    value = " ".join(str(text or "").lower().replace("at ", "").split())
    if value in ("", "once", "none", "now"):
        return None
    if match := re.fullmatch(r"every (\d{1,2}) hours?", value):
        hours = int(match.group(1))
        if not 1 <= hours <= 24:
            raise ValueError("every N hours needs N between 1 and 24")
        return {"every": "hours", "n": hours}
    time_match = re.search(r"(\d{1,2}):(\d{2})$", value)
    if not time_match:
        raise ValueError("Give a time, like 'daily 08:00', 'weekdays 07:30', 'weekly monday 09:00' or 'every 4 hours'")
    hour, minute = int(time_match.group(1)), int(time_match.group(2))
    if hour > 23 or minute > 59:
        raise ValueError("That is not a valid time of day")
    at = f"{hour:02d}:{minute:02d}"
    head = value[: time_match.start()].strip()
    if head in ("daily", "every day", "each day"):
        return {"every": "day", "at": at}
    if head in ("weekdays", "every weekday", "on weekdays"):
        return {"every": "weekday", "at": at}
    words = head.replace("every ", "").replace("weekly ", "").replace("on ", "").strip()
    day = next((i for i, name in enumerate(DAYS) if name.startswith(words[:3]) and len(words) >= 3), None)
    if day is not None:
        return {"every": "week", "day": day, "at": at}
    raise ValueError(f"Could not understand the schedule '{text}'")


def describe_schedule(schedule: dict[str, Any] | None) -> str:
    if not schedule:
        return "Once"
    if schedule["every"] == "hours":
        return f"Every {schedule['n']} hour{'s' if schedule['n'] != 1 else ''}"
    if schedule["every"] == "day":
        return f"Every day at {schedule['at']}"
    if schedule["every"] == "weekday":
        return f"Weekdays at {schedule['at']}"
    return f"Every {DAYS[schedule['day']].capitalize()} at {schedule['at']}"


def next_run(schedule: dict[str, Any], after: datetime) -> datetime:
    """The first scheduled moment strictly after ``after`` (an aware local time)."""
    if schedule["every"] == "hours":
        return after + timedelta(hours=schedule["n"])
    hour, minute = (int(part) for part in schedule["at"].split(":"))
    candidate = after.replace(hour=hour, minute=minute, second=0, microsecond=0)
    for _ in range(8):
        if candidate > after and (
            schedule["every"] == "day"
            or (schedule["every"] == "weekday" and candidate.weekday() < 5)
            or (schedule["every"] == "week" and candidate.weekday() == schedule["day"])
        ):
            return candidate
        candidate += timedelta(days=1)
    raise ValueError("Schedule has no next run")


def _now() -> datetime:
    return datetime.now().astimezone()


def _iso(moment: datetime) -> str:
    return moment.astimezone(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def _utc() -> str:
    return _iso(_now())


# --- storage ------------------------------------------------------------------------------------


class Plans:
    """Plans and their steps in SQLite (schema v6)."""

    def __init__(self, store: Any) -> None:
        self.store = store

    def _plan(self, row: Any, conn: Any) -> dict[str, Any]:
        plan = dict(row)
        plan["schedule"] = json.loads(plan["schedule"]) if plan["schedule"] else None
        plan["schedule_text"] = describe_schedule(plan["schedule"])
        plan["steps"] = [dict(s) for s in conn.execute("SELECT * FROM plan_steps WHERE plan_id = ? ORDER BY ordinal", (plan["id"],))]
        return plan

    def get(self, plan_id: int) -> dict[str, Any] | None:
        with self.store._connect() as conn:
            row = conn.execute("SELECT * FROM plans WHERE id = ?", (plan_id,)).fetchone()
            return self._plan(row, conn) if row else None

    def list(self) -> list[dict[str, Any]]:
        with self.store._connect() as conn:
            return [self._plan(row, conn) for row in conn.execute("SELECT * FROM plans ORDER BY id DESC")]

    def create(
        self,
        title: str,
        goal: str,
        steps: list[dict[str, str]],
        schedule: dict[str, Any] | None = None,
        *,
        origin_conversation_id: int | None = None,
        provider: str | None = None,
        model: str | None = None,
        kind: str | None = None,
    ) -> dict[str, Any]:
        title, goal = _clean(title, 120), _clean(goal, 2000)
        steps = _clean_steps(steps)
        if not title or not goal:
            raise ValueError("A plan needs a title and a goal")
        now = _utc()
        with self.store._connect() as conn:
            plan_id = conn.execute(
                "INSERT INTO plans (title, goal, status, schedule, origin_conversation_id, provider, model, kind, created_at, updated_at) "
                "VALUES (?, ?, 'proposed', ?, ?, ?, ?, ?, ?, ?)",
                (title, goal, json.dumps(schedule) if schedule else None, origin_conversation_id, provider, model, kind, now, now),
            ).lastrowid
            conn.executemany(
                "INSERT INTO plan_steps (plan_id, ordinal, title, instruction) VALUES (?, ?, ?, ?)",
                [(plan_id, i, s["title"], s["instruction"]) for i, s in enumerate(steps, start=1)],
            )
        return self.get(plan_id)  # type: ignore[return-value]

    def edit(
        self,
        plan_id: int,
        *,
        title: str,
        goal: str,
        steps: list[dict[str, str]],
        schedule: dict[str, Any] | None,
        provider: str | None = None,
        model: str | None = None,
    ) -> dict[str, Any]:
        """``model`` None: the plan uses the model of the chat it came from (or the default)."""
        plan = self._require(plan_id)
        if plan["status"] not in EDITABLE:
            raise ValueError("Pause the plan before changing it")
        steps = _clean_steps(steps)
        with self.store._connect() as conn:
            conn.execute(
                "UPDATE plans SET title = ?, goal = ?, schedule = ?, provider = ?, model = ?, updated_at = ? WHERE id = ?",
                (
                    _clean(title, 120) or plan["title"], _clean(goal, 2000) or plan["goal"],
                    json.dumps(schedule) if schedule else None, provider if model else None, model or None, _utc(), plan_id,
                ),
            )
            conn.execute("DELETE FROM plan_steps WHERE plan_id = ?", (plan_id,))
            conn.executemany(
                "INSERT INTO plan_steps (plan_id, ordinal, title, instruction) VALUES (?, ?, ?, ?)",
                [(plan_id, i, s["title"], s["instruction"]) for i, s in enumerate(steps, start=1)],
            )
        return self.get(plan_id)  # type: ignore[return-value]

    def _require(self, plan_id: int) -> dict[str, Any]:
        plan = self.get(plan_id)
        if plan is None:
            raise KeyError(plan_id)
        return plan

    def set_status(self, plan_id: int, status: str, **fields: Any) -> None:
        if not set(fields) <= _PLAN_FIELDS:
            raise ValueError(f"Unknown plan fields: {set(fields) - _PLAN_FIELDS}")
        columns = ", ".join(f"{name} = ?" for name in fields)
        with self.store._connect() as conn:
            conn.execute(
                f"UPDATE plans SET status = ?, updated_at = ?{', ' + columns if columns else ''} WHERE id = ?",
                (status, _utc(), *fields.values(), plan_id),
            )

    def set_step(self, step_id: int, status: str, **fields: Any) -> None:
        if not set(fields) <= _STEP_FIELDS:
            raise ValueError(f"Unknown step fields: {set(fields) - _STEP_FIELDS}")
        columns = ", ".join(f"{name} = ?" for name in fields)
        with self.store._connect() as conn:
            conn.execute(
                f"UPDATE plan_steps SET status = ?{', ' + columns if columns else ''} WHERE id = ?",
                (status, *fields.values(), step_id),
            )

    def reset_steps(self, plan_id: int) -> None:
        with self.store._connect() as conn:
            conn.execute(
                "UPDATE plan_steps SET status = 'pending', result = NULL, error = NULL, started_at = NULL, finished_at = NULL WHERE plan_id = ?",
                (plan_id,),
            )

    def delete(self, plan_id: int) -> bool:
        with self.store._connect() as conn:
            return conn.execute("DELETE FROM plans WHERE id = ?", (plan_id,)).rowcount > 0

    # --- lifecycle ---------------------------------------------------------------------------

    def approve(self, plan_id: int) -> dict[str, Any]:
        """Approved: a one-off plan runs now; a scheduled one at its next time."""
        plan = self._require(plan_id)
        if plan["status"] not in ("proposed", "paused", "done", "failed", "cancelled"):
            raise ValueError(f"A {plan['status']} plan cannot be approved")
        due = _now() if not plan["schedule"] else next_run(plan["schedule"], _now())
        if plan["status"] in ("done", "failed", "cancelled"):
            self.reset_steps(plan_id)
        self.set_status(plan_id, "approved", next_run_at=_iso(due), error=None)
        return self._require(plan_id)

    def run_now(self, plan_id: int) -> dict[str, Any]:
        plan = self._require(plan_id)
        if plan["status"] == "proposed":
            raise ValueError("Approve the plan first")
        if plan["status"] in ACTIVE:
            raise ValueError("The plan is already running")
        if plan["status"] in ("done", "failed", "cancelled"):
            self.reset_steps(plan_id)
        self.set_status(plan_id, "approved", next_run_at=_utc(), error=None)
        return self._require(plan_id)

    def pause(self, plan_id: int) -> dict[str, Any]:
        """Stop after the step that is running now (its result is kept)."""
        plan = self._require(plan_id)
        if plan["status"] not in ("approved", "running", "waiting"):
            raise ValueError(f"A {plan['status']} plan cannot be paused")
        self.set_status(plan_id, "paused")
        return self._require(plan_id)

    def resume(self, plan_id: int) -> dict[str, Any]:
        """Carry on from the first unfinished step."""
        plan = self._require(plan_id)
        if plan["status"] != "paused":
            raise ValueError("Only a paused plan can be resumed")
        pending = any(s["status"] == "pending" for s in plan["steps"])
        started = any(s["status"] == "done" for s in plan["steps"])
        if pending and started:
            self.set_status(plan_id, "running")
        else:
            due = _now() if not plan["schedule"] else next_run(plan["schedule"], _now())
            self.set_status(plan_id, "approved", next_run_at=_iso(due))
        return self._require(plan_id)

    def due(self) -> dict[str, Any] | None:
        """The next plan to work on: an interrupted one first, then the most overdue."""
        with self.store._connect() as conn:
            row = conn.execute("SELECT id FROM plans WHERE status IN ('running', 'waiting') ORDER BY updated_at LIMIT 1").fetchone()
            if row is None:
                row = conn.execute(
                    "SELECT id FROM plans WHERE status = 'approved' AND next_run_at IS NOT NULL AND next_run_at <= ? "
                    "ORDER BY next_run_at LIMIT 1",
                    (_utc(),),
                ).fetchone()
        return self.get(row[0]) if row else None

    def recover(self) -> int:
        """After a restart: a step that was running is run again; finished steps stay finished."""
        with self.store._connect() as conn:
            return conn.execute("UPDATE plan_steps SET status = 'pending', started_at = NULL WHERE status = 'running'").rowcount


def _clean(value: Any, limit: int) -> str:
    return " ".join(str(value or "").split())[:limit]


def _clean_steps(steps: Any) -> list[dict[str, str]]:
    if not isinstance(steps, list) or not steps:
        raise ValueError("A plan needs at least one step")
    if len(steps) > MAX_STEPS:
        raise ValueError(f"A plan can have at most {MAX_STEPS} steps")
    cleaned = []
    for step in steps:
        if isinstance(step, str):
            step = {"title": step[:80], "instruction": step}
        if not isinstance(step, dict):
            raise ValueError("Each step needs a title and an instruction")
        title = _clean(step.get("title") or step.get("instruction"), 120)
        instruction = str(step.get("instruction") or step.get("title") or "").strip()[:4000]
        if not title or not instruction:
            raise ValueError("Each step needs a title and an instruction")
        cleaned.append({"title": title, "instruction": instruction})
    return cleaned


# --- the runner ---------------------------------------------------------------------------------


def step_prompt(plan: dict[str, Any], step: dict[str, Any]) -> str:
    now = _now()
    lines = [
        # Models do not know the date; a briefing dated yesterday was seen live without this.
        f"Today is {now.strftime('%A')} {now.day} {now.strftime('%B %Y')} ({now.date().isoformat()}), {now.strftime('%H:%M')} local time.",
        f"You are carrying out step {step['ordinal']} of {len(plan['steps'])} of a plan the user approved.",
        f"Plan: {plan['title']}",
        f"Goal: {plan['goal']}",
        "",
        "Steps:",
    ]
    for other in plan["steps"]:
        mark = "done" if other["status"] == "done" else ("this step" if other["id"] == step["id"] else "later")
        lines.append(f"{other['ordinal']}. {other['title']} ({mark})")
    finished = [s for s in plan["steps"] if s["status"] == "done" and s["result"]]
    if finished:
        lines += ["", "Results of the finished steps:"]
        for other in finished:
            result = other["result"][:RESULT_IN_PROMPT] + ("…" if len(other["result"]) > RESULT_IN_PROMPT else "")
            lines += [f"Step {other['ordinal']} — {other['title']}:", result, ""]
    lines += [
        "",
        f"Now do step {step['ordinal']}: {step['instruction']}",
        "Use tools when they help. Do only this step. Finish with its result: what you did and what you found or made.",
    ]
    return "\n".join(lines)


class PlanRunner:
    """Works through approved plans, one at a time, in the background of the server."""

    def __init__(self, app: Any) -> None:
        self.app = app
        self.plans: Plans = app.state.plans
        self.current: int | None = None
        self._scope: anyio.CancelScope | None = None
        self._wake: asyncio.Event | None = None

    def wake(self) -> None:
        if self._wake is not None:
            self._wake.set()

    def cancel_current(self, plan_id: int) -> None:
        if self.current == plan_id and self._scope is not None:
            self._scope.cancel()

    async def run_forever(self, poll_s: float = 15.0) -> None:
        recovered = self.plans.recover()
        if recovered:
            log.info("Resuming %d interrupted plan step(s)", recovered)
        while True:
            self._wake = asyncio.Event()
            plan = self.plans.due()
            if plan is not None:
                try:
                    await self.run_plan(plan["id"])
                except Exception:  # a broken plan must not stop the others
                    log.exception("Plan %s failed unexpectedly", plan["id"])
                    self.plans.set_status(plan["id"], "failed", error="Internal error while running the plan")
                continue
            with anyio.move_on_after(poll_s):
                await self._wake.wait()

    def _conversation(self, plan: dict[str, Any]) -> dict[str, Any]:
        store = self.app.state.store
        conversation = store.get_conversation(plan["conversation_id"]) if plan["conversation_id"] else None
        if conversation is None:
            conversation = store.create_conversation(title=f"Plan: {plan['title']}")
            self.plans.set_status(plan["id"], plan["status"], conversation_id=conversation["id"])
        return conversation

    async def _model(self, plan: dict[str, Any]) -> tuple[Any, str]:
        from backend.services import load_settings, resolve_model

        store = self.app.state.store
        provider_id, model = plan["provider"], plan["model"]
        if not model and plan["origin_conversation_id"]:
            origin = store.get_conversation(plan["origin_conversation_id"])
            if origin:
                provider_id, model = origin["provider"], origin["model"]
        return await resolve_model(self.app.state.registry, load_settings(store), provider_id, model)

    async def run_plan(self, plan_id: int) -> dict[str, Any]:
        plan = self.plans.get(plan_id)
        if plan is None:
            raise KeyError(plan_id)
        if plan["status"] == "approved":
            self.plans.set_status(plan_id, "running", runs=plan["runs"] + 1, last_run_at=_utc(), error=None)
        self.current = plan_id
        try:
            while True:
                plan = self.plans.get(plan_id)
                if plan is None or plan["status"] not in ACTIVE:
                    return plan or {}
                step = next((s for s in plan["steps"] if s["status"] == "pending"), None)
                if step is None:
                    return self._finish(plan)
                ok = await self._run_step(plan, step)
                if not ok:
                    plan = self.plans.get(plan_id)
                    if plan and plan["status"] in ACTIVE:
                        self.plans.set_status(plan_id, "failed", error=f"Step {step['ordinal']} failed")
                    return self.plans.get(plan_id) or {}
        finally:
            self.current = None
            self._scope = None

    def _finish(self, plan: dict[str, Any]) -> dict[str, Any]:
        if plan["schedule"]:
            # Done for now: keep the results visible until the next run resets the steps.
            self.plans.set_status(plan["id"], "approved", next_run_at=_iso(next_run(plan["schedule"], _now())))
            with self.app.state.store._connect() as conn:  # the next run starts fresh
                conn.execute("UPDATE plan_steps SET status = 'pending' WHERE plan_id = ?", (plan["id"],))
        else:
            self.plans.set_status(plan["id"], "done", next_run_at=None)
        return self.plans.get(plan["id"])  # type: ignore[return-value]

    async def _run_step(self, plan: dict[str, Any], step: dict[str, Any]) -> bool:
        from backend.api.chat import begin_turn

        app = self.app
        self.plans.set_step(step["id"], "running", started_at=_utc(), result=None, error=None)
        try:
            provider, model = await self._model(plan)
            conversation = self._conversation(plan)
            turn = await begin_turn(
                app,
                store=app.state.store,
                settings_store=app.state.store,
                conversation=conversation,
                content=step_prompt(plan, step),
                attached=[],
                provider=provider,
                model=model,
                library=app.state.library,
                workspace=app.state.workspace,
                tools=[t for t in app.state.tools if t.name != "propose_plan"],  # a plan does not make plans
                approval_timeout_s=PLAN_APPROVAL_TIMEOUT_S,
                background=True,
                select_tools=False,  # unattended: nobody could point out a tool the step's words did not name
            )
        except Exception as exc:
            self.plans.set_step(step["id"], "failed", error=str(exc), finished_at=_utc())
            return False

        answer, error = "", None
        self._scope = anyio.CancelScope()
        with self._scope:
            async for line in turn:
                event = json.loads(line)
                kind = event["type"]
                if kind == "approval_required":
                    self.plans.set_status(plan["id"], "waiting")
                elif kind == "approval_resolved":
                    current = self.plans.get(plan["id"])
                    if current and current["status"] == "waiting":
                        self.plans.set_status(plan["id"], "running")
                elif kind == "done":
                    answer = (event.get("message") or {}).get("content") or event.get("content") or ""
                    if event.get("fallback"):  # a summary of an unfinished attempt is not the step's result
                        error = event.get("detail") or "The model gave no result"
                elif kind == "error":
                    error = event.get("detail") or "The step failed"
        if self._scope.cancelled_caught:
            await turn.aclose()
            self.plans.set_step(step["id"], "failed", error="Cancelled", finished_at=_utc())
            return False
        if error or not answer.strip():
            self.plans.set_step(step["id"], "failed", error=error or "The model gave no result", finished_at=_utc())
            return False
        self.plans.set_step(step["id"], "done", result=answer.strip(), finished_at=_utc())
        return True


# --- the model's tool ----------------------------------------------------------------------------


async def propose_plan(arguments: dict[str, Any], context: ToolContext) -> str:
    if context.plans is None:
        raise ToolError("Plans are not available here")
    try:
        schedule = parse_schedule(arguments.get("schedule"))
        plan = context.plans.create(
            arguments["title"],
            arguments["goal"],
            arguments["steps"],
            schedule,
            origin_conversation_id=context.conversation_id,
        )
    except ValueError as exc:
        raise ToolError(str(exc)) from None
    steps = "\n".join(f"{s['ordinal']}. {s['title']}" for s in plan["steps"])
    return (
        f"Proposed plan {plan['id']} '{plan['title']}' ({plan['schedule_text'].lower()}):\n{steps}\n"
        "Nothing runs until the user approves it in the Plans view. Tell them it is waiting for their review."
    )


def plan_tools() -> list[Tool]:
    return [
        Tool(
            name="propose_plan",
            description=(
                "Propose a multi-step plan for work that takes several actions or should repeat on a schedule "
                "(e.g. research then write a report; a daily briefing). The user reviews and approves it; then it "
                "runs step by step on its own, using the same tools. Each step's instruction must be self-contained."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "title": {"type": "string", "description": "Short name, e.g. 'Daily briefing'"},
                    "goal": {"type": "string", "description": "What the plan should achieve, in one or two sentences"},
                    "steps": {
                        "type": "array",
                        "description": "1-12 steps in order, each {title, instruction}",
                        "items": {
                            "type": "object",
                            "properties": {"title": {"type": "string"}, "instruction": {"type": "string"}},
                            "required": ["title", "instruction"],
                        },
                    },
                    "schedule": {
                        "type": "string",
                        "description": "Optional: 'daily 08:00', 'weekdays 07:30', 'weekly monday 09:00', 'every 4 hours'. Omit to run once.",
                    },
                },
                "required": ["title", "goal", "steps"],
            },
            risk="create",  # it only creates a proposal; nothing runs until the user approves
            run=propose_plan,
        )
    ]
