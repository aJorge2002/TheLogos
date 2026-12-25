"""Agora as a company: departments that work side by side and hand work to each other.

    Director   — oversees the floor; opens orders for other departments when the owner asks
    Sales      — qualifies businesses, chases missing contact details, schedules follow-ups
    Web Studio — business name in → finished website out (backend/agora/webstudio.py)
    Outreach   — email drafts the owner approves and sends himself (backend/agora/outreach.py)

Each department has one worker (an asyncio task), so departments run concurrently while each
works on one order at a time. When an order finishes, its department hands off by creating the
next order (``parent_id`` links them); auto-handoff can be switched off per department.

Every model call is an ordinary agent turn (``begin_turn``): memories, knowledge, Praxis policy,
approvals (12 h, as for plans) and the audit log apply. Department actions that are not model
calls (writing a site's files, moving a prospect to "Site built") are written to the audit log too.

Resumable: finished phases live in the order's ``result``; on startup running orders are queued
again and pick up at the first unfinished phase.
"""

from __future__ import annotations

import asyncio
import json
import logging
import re
from datetime import datetime
from typing import Any, Awaitable, Callable

import anyio

from backend.agora.orders import DEPARTMENT_LABELS, DEPARTMENTS, OPEN, Drafts, OrderError, Sites, WorkOrders, load_profile

log = logging.getLogger("logos.agora")

DEFAULT_MODEL = "qwen3:8b"
DEPARTMENT_NUM_CTX = 16384
APPROVAL_TIMEOUT_S = 12 * 3600  # as for plans: department work runs unattended
STUCK_AFTER_MIN = 45
# Seen live (2026-12-03): after a graphics fault the model ran on the processor, a token every few
# seconds, so no read ever timed out and a build sat at "Writing the copy" for 30 minutes. A
# department's model call now fails when nothing arrives for REPLY_STALL_S, or one answer takes
# longer than REPLY_LIMIT_S (a normal answer with thinking takes 1-4 minutes on the Arc 140V).
REPLY_STALL_S = 180.0
REPLY_LIMIT_S = 900.0


class DepartmentError(Exception):
    """The order cannot be finished; the message is shown to the owner."""


class Outcome:
    """What a department handler returns: done, or waiting for the owner."""

    def __init__(self, status: str = "done", progress: str = "", **result: Any) -> None:
        assert status in ("done", "waiting_owner")
        self.status, self.progress, self.result = status, progress, result


Handler = Callable[["Company", dict[str, Any]], Awaitable[Outcome]]


def today_line() -> str:
    now = datetime.now().astimezone()
    return f"Today is {now.strftime('%A')} {now.day} {now.strftime('%B %Y')} ({now.date().isoformat()})."


def _duration(seconds: float) -> str:
    return f"{seconds / 60:g} minutes" if seconds >= 60 else f"{seconds:g} seconds"


def extract_json(text: str) -> Any:
    """The first JSON object in a model's answer (code fences and chatter around it are ignored)."""
    text = re.sub(r"<think>.*?</think>", "", text, flags=re.S)
    start = text.find("{")
    if start < 0:
        raise ValueError("The answer contained no JSON object")
    try:
        value, _ = json.JSONDecoder().raw_decode(text[start:])
    except ValueError as exc:
        raise ValueError(f"The JSON could not be read: {exc}") from None
    if not isinstance(value, dict):
        raise ValueError("The answer must be a JSON object")
    return value


class Company:
    def __init__(self, app: Any) -> None:
        self.app = app
        self.store = app.state.store
        self.prospects = app.state.prospects
        self.orders = WorkOrders(self.store)
        self.sites = Sites(self.store)
        self.drafts = Drafts(self.store)
        self.current: dict[str, int | None] = {d: None for d in DEPARTMENTS}
        self._scopes: dict[str, anyio.CancelScope | None] = {d: None for d in DEPARTMENTS}
        self._wake: dict[str, asyncio.Event | None] = {d: None for d in DEPARTMENTS}
        self.running = False
        self.stage: dict[str, str | None] = {d: None for d in DEPARTMENTS}  # what its model is doing now
        self.resuming: set[int] = set()
        self.reply_stall_s = REPLY_STALL_S
        self.reply_limit_s = REPLY_LIMIT_S
        from backend.agora import departments

        self.handlers: dict[tuple[str, str], Handler] = departments.handlers()

    # --- configuration -------------------------------------------------------------------------

    @property
    def sites_root(self):
        root = self.app.state.config.websites_dir
        root.mkdir(parents=True, exist_ok=True)
        return root

    def profile(self) -> dict[str, Any]:
        return load_profile(self.store)

    # --- the workers ---------------------------------------------------------------------------

    def wake(self, department: str | None = None) -> None:
        for d in [department] if department else DEPARTMENTS:
            event = self._wake.get(d)
            if event is not None:
                event.set()

    async def run_forever(self, poll_s: float = 20.0) -> None:
        self.sites_root  # make sure the websites folder exists
        self.resuming = set(self.orders.recover())  # interrupted work goes ahead of newer orders
        if self.resuming:
            log.info("Resuming %d interrupted work order(s)", len(self.resuming))
        self.running = True
        try:
            async with anyio.create_task_group() as group:
                for department in DEPARTMENTS:
                    group.start_soon(self._worker, department, poll_s)
        finally:
            self.running = False

    async def _worker(self, department: str, poll_s: float) -> None:
        while True:
            self._wake[department] = asyncio.Event()
            order = self.orders.next_queued(department, self.resuming)
            if order is not None:
                self.resuming.discard(order["id"])
            if order is not None:
                try:
                    await self.run_order(order["id"])
                except Exception:  # one broken order must not stop the department
                    log.exception("Work order %s failed unexpectedly", order["id"])
                    self.orders.set(order["id"], "failed", error="Internal error while working on this order", finished_at=_now())
                continue
            with anyio.move_on_after(poll_s):
                await self._wake[department].wait()  # type: ignore[union-attr]

    async def run_order(self, order_id: int) -> dict[str, Any]:
        order = self.orders.get(order_id)
        if order is None:
            raise KeyError(order_id)
        department = order["department"]
        handler = self.handlers.get((department, order["kind"]))
        if handler is None:
            return self.orders.set(order_id, "failed", error=f"{DEPARTMENT_LABELS[department]} cannot do '{order['kind']}'", finished_at=_now())
        # A new attempt gets a fresh conversation: seen live, a retry shown its own earlier
        # rejected answers repeated the same mistake. (Finished phases are kept in the result.)
        order = self.orders.set(
            order_id, "running", started_at=order["started_at"] or _now(), attempts=order["attempts"] + 1, error=None,
            conversation_id=None,
        )
        self.current[department] = order_id
        scope = anyio.CancelScope()
        self._scopes[department] = scope
        try:
            with scope:
                outcome = await handler(self, order)
            if scope.cancelled_caught:
                current = self.orders.get(order_id)
                if current and current["status"] == "running":
                    self.orders.set(order_id, "cancelled", finished_at=_now())
                return self.orders.get(order_id)  # type: ignore[return-value]
        except DepartmentError as exc:
            log.info("Work order %s failed: %s", order_id, exc)
            return self.orders.set(order_id, "failed", error=str(exc)[:2000], finished_at=_now())
        finally:
            self.current[department] = None
            self._scopes[department] = None
        current = self.orders.get(order_id)
        if current is None or current["status"] == "cancelled":
            return current or {}
        result = {**current["result"], **outcome.result}
        fields: dict[str, Any] = {"result": result, "progress": outcome.progress or current["progress"]}
        if outcome.status == "done":
            fields["finished_at"] = _now()
        return self.orders.set(order_id, outcome.status, **fields)

    # --- what departments use ------------------------------------------------------------------

    def progress(self, order: dict[str, Any], text: str, **result: Any) -> dict[str, Any]:
        """Show progress on the Floor, and keep finished phases (``result``) for resuming."""
        current = self.orders.get(order["id"]) or order
        merged = {**current["result"], **result}
        order["result"] = merged
        return self.orders.set(order["id"], progress=text[:300], result=merged)

    def handoff(
        self, order: dict[str, Any], department: str, kind: str, payload: dict[str, Any] | None = None, *, back: bool = False, not_before: str | None = None, always: bool = False
    ) -> dict[str, Any] | None:
        """Pass work on to the next department (or ``back`` with a reason). Nothing is handed on
        when the owner switched auto-handoff off for this department (unless ``always``)."""
        if not always and not self.profile()["auto_handoff"][order["department"]]:
            return None
        if order.get("prospect_id") and self.orders.open_for(department, kind, order["prospect_id"]):
            return None  # the same work is already queued
        child = self.orders.create(
            department,
            kind,
            prospect_id=order.get("prospect_id"),
            input={**(payload or {}), "from": order["department"], **({"sent_back": True} if back else {})},
            parent_id=order["id"],
            created_by="agent",
            not_before=not_before,
        )
        self.wake(department)
        return child

    def audit(self, order: dict[str, Any], action: str, arguments: dict[str, Any], *, risk: str = "create", result: str = "", error: str | None = None) -> None:
        """Department actions that are not model calls are recorded like tool calls (append-only)."""
        self.store.append_audit(
            tool=f"agora.{order['department']}.{action}",
            arguments={"order": order["id"], **arguments},
            risk=risk,
            decision="allowed",
            decided_by="user",  # the owner asked for this work (an order or auto-handoff they left on)
            status="error" if error else "ok",
            conversation_id=order.get("conversation_id"),
            result=result or None,
            error=error,
        )

    def _conversation(self, order: dict[str, Any]) -> dict[str, Any]:
        conversation = self.store.get_conversation(order["conversation_id"]) if order.get("conversation_id") else None
        if conversation is None:
            who = order.get("prospect_name") or f"order {order['id']}"
            conversation = self.store.create_conversation(title=f"{DEPARTMENT_LABELS[order['department']]} · {who}", origin="department")
            self.orders.set(order["id"], conversation_id=conversation["id"])
            order["conversation_id"] = conversation["id"]
        return conversation

    async def _model(self, department: str) -> tuple[Any, str]:
        from backend.nous import ProviderError
        from backend.services import load_settings, resolve_model

        registry = self.app.state.registry
        settings = load_settings(self.store)
        wanted = self.profile()["models"][department] or DEFAULT_MODEL
        try:
            return await resolve_model(registry, settings, None, wanted)
        except ProviderError:
            if self.profile()["models"][department]:
                raise DepartmentError(f"The model chosen for {DEPARTMENT_LABELS[department]} ({wanted}) is not available") from None
            return await resolve_model(registry, settings, None, None)

    async def ask(self, order: dict[str, Any], prompt: str) -> tuple[str, str]:
        """One agent turn in the order's own conversation; returns (answer, model)."""
        from backend.api.chat import begin_turn

        app = self.app
        provider, model = await self._model(order["department"])
        conversation = self._conversation(order)
        turn = await begin_turn(
            app,
            store=self.store,
            settings_store=self.store,
            conversation=conversation,
            content=prompt,
            attached=[],
            provider=provider,
            model=model,
            library=app.state.library,
            workspace=app.state.workspace,
            tools=[],  # each department step is narrow: it answers, it does not act
            approval_timeout_s=APPROVAL_TIMEOUT_S,
            num_ctx=DEPARTMENT_NUM_CTX,
            company=self,
            background=True,
        )
        answer, error = "", None
        stalled = False
        try:
            with anyio.move_on_after(self.reply_limit_s) as whole:
                events = turn.__aiter__()
                while True:
                    with anyio.move_on_after(self.reply_stall_s) as gap:
                        try:
                            line = await events.__anext__()
                        except StopAsyncIteration:
                            break
                    if gap.cancelled_caught:
                        stalled = True
                        break
                    event = json.loads(line)
                    if event["type"] == "waiting":  # a chat goes first: that time is not the model's
                        whole.deadline += event["seconds"]
                        continue
                    self.stage[order["department"]] = {"thinking": "thinking", "delta": "writing"}.get(event["type"], self.stage[order["department"]] or "reading")
                    if event["type"] == "approval_required":
                        self.orders.set(order["id"], "waiting_owner", progress="Waiting for your approval")
                    elif event["type"] == "approval_resolved":
                        self.orders.set(order["id"], "running")
                    elif event["type"] == "done":
                        answer = (event.get("message") or {}).get("content") or event.get("content") or ""
                    elif event["type"] == "error":
                        error = event.get("detail") or "The model failed"
        finally:
            self.stage[order["department"]] = None
            await turn.aclose()  # as a Stop in chat: the partial reply is kept in the order's conversation
        hint = "It may be stuck on the graphics chip: quit Ollama from the tray, start it again, then Retry."
        if stalled:
            log.warning("Order %s: no reply from %s for %.0f s", order["id"], model, self.reply_stall_s)
            raise DepartmentError(f"The model ({model}) gave no reply for {_duration(self.reply_stall_s)}. {hint}")
        if whole.cancelled_caught:
            log.warning("Order %s: %s took longer than %.0f s", order["id"], model, self.reply_limit_s)
            raise DepartmentError(f"The model ({model}) took too long: over {_duration(self.reply_limit_s)} for one answer. {hint}")
        if error:
            raise DepartmentError(f"The model failed: {error}")
        return answer, model

    async def ask_json(
        self,
        order: dict[str, Any],
        prompt: str,
        validate: Callable[[dict[str, Any]], dict[str, Any]],
        *,
        repairs: int = 1,
        on_problem: Callable[[int, str], None] | None = None,
    ) -> tuple[dict[str, Any], str]:
        """Strict JSON from the model: validated, up to ``repairs`` repair attempts with the error, then fail
        clearly. ``on_problem(attempt, why)`` hears about each refused answer (shown in the build log)."""
        answer, model = await self.ask(order, prompt)
        for attempt in range(repairs + 1):
            try:
                return validate(extract_json(answer)), model
            except ValueError as exc:
                problem = str(exc)
            if on_problem is not None:
                on_problem(attempt + 1, problem)
            if attempt == repairs:
                break
            answer, model = await self.ask(
                order,
                f"That answer was not usable: {problem}\nReply again with the complete corrected JSON object only, following every rule above.",
            )
        tries = "twice in a row" if repairs == 1 else f"{repairs + 1} times in a row"
        raise DepartmentError(f"The model's answer was not usable {tries}: {problem}")

    async def release_model(self, department: str) -> None:
        """Unload the department's chat model where the provider can (Ollama), so the image model
        has the graphics memory. Best effort: the next question simply loads it again."""
        try:
            provider, model = await self._model(department)
        except Exception:
            return
        release = getattr(provider, "release", None)
        if release is not None:
            try:
                await release(model)
            except Exception as exc:
                log.info("Could not release %s: %s", model, exc)

    async def take_previews(self, folder: Any) -> dict[str, Any]:
        """Desktop and mobile screenshots of a site (headless Microsoft Edge)."""
        from backend.agora.webstudio import take_previews

        return await take_previews(self.app.state.config.edge_path, folder)

    # --- the owner's actions -------------------------------------------------------------------

    def assign(
        self,
        department: str,
        kind: str,
        *,
        prospect_ids: list[int] | None = None,
        business_names: list[str] | None = None,
        created_by: str = "owner",
        input: dict[str, Any] | None = None,
    ) -> list[dict[str, Any]]:
        """Open orders for these businesses (new names become prospects). Work already queued for
        a business is not queued twice."""
        ids = [int(i) for i in prospect_ids or []]
        for name in business_names or []:
            name = " ".join(str(name).split())
            if not name:
                continue
            ids.append(self.prospect_for_name(name, origin="agent" if created_by == "agent" else "user")["id"])
        created = []
        for prospect_id in dict.fromkeys(ids):
            if self.prospects.get(prospect_id) is None:
                raise OrderError(f"No prospect #{prospect_id}")
            existing = self.orders.open_for(department, kind, prospect_id)
            if existing:
                created.append(existing)
                continue
            created.append(self.orders.create(department, kind, prospect_id=prospect_id, input=input or {}, created_by=created_by))
        if not ids:
            created.append(self.orders.create(department, kind, input=input or {}, created_by=created_by))
        self.wake(department)
        return created

    def upsert_business(self, details: dict[str, Any], *, origin: str = "user") -> dict[str, Any]:
        """A business from a pasted list: a new one is added with everything given; for one already
        known, details only fill fields that are empty (nothing entered before is overwritten)."""
        from backend.agora.prospects import FIELDS

        given = {k: str(v).strip() for k, v in details.items() if k in FIELDS and k != "name" and v not in (None, "")}
        prospect = self.prospect_for_name(" ".join(str(details.get("name") or "").split()), origin=origin, values=given)
        missing = {k: v for k, v in given.items() if not prospect.get(k)}
        if missing:
            prospect = self.prospects.update(prospect["id"], missing, origin=origin)
        return prospect

    def prospect_for_name(self, name: str, *, origin: str = "user", values: dict[str, Any] | None = None) -> dict[str, Any]:
        with self.store._connect() as conn:
            row = conn.execute("SELECT id FROM prospects WHERE lower(name) = lower(?) ORDER BY id LIMIT 1", (name,)).fetchone()
        if row:
            return self.prospects.get(row[0])
        return self.prospects.create({**(values or {}), "name": name}, origin=origin, source="web_studio")

    def build(self, name: str, details: dict[str, Any] | None = None) -> dict[str, Any]:
        """Web Studio's one button: business name in, site (and then an outreach draft) out. ``details``
        is the owner's brief (trade, town, contacts, colours, voice, facts), kept on the business: unlike a
        pasted list, what the owner types here replaces what was there."""
        name = " ".join(name.split())
        given = {k: str(v).strip() for k, v in (details or {}).items() if v is not None and str(v).strip()}
        prospect = self.prospect_for_name(name, values=given)
        changed = {k: v for k, v in given.items() if prospect.get(k) != v}
        if changed:
            self.prospects.update(prospect["id"], changed, origin="user")
        return self.assign("web_studio", "build_site", prospect_ids=[prospect["id"]])[0]

    def site_order(self, prospect_id: int) -> dict[str, Any] | None:
        """The unfinished Web Studio order for this business, building or revising."""
        return self.orders.open_for("web_studio", "build_site", prospect_id) or self.orders.open_for("web_studio", "revise_site", prospect_id)

    def rework_site(self, site: dict[str, Any], request: str | None = None) -> dict[str, Any]:
        """Rebuild a site from scratch, or (with a ``request``) change only what the owner asks for. The
        current version stays online until the new one is finished (backend/agora/webstudio.py)."""
        busy = self.site_order(site["prospect_id"])
        if busy is not None:
            raise OrderError(f"Web Studio is already working on this site (order {busy['id']}). Wait for it or cancel it first.")
        if request is None:
            return self.assign("web_studio", "build_site", prospect_ids=[site["prospect_id"]], input={"rebuild": True})[0]
        if site["status"] != "ready":
            raise OrderError("There is no finished version to change yet. Build the site first.")
        return self.assign("web_studio", "revise_site", prospect_ids=[site["prospect_id"]], input={"reason": " ".join(request.split())})[0]

    def retry(self, order_id: int) -> dict[str, Any]:
        order = self._require(order_id)
        if order["status"] not in ("failed", "cancelled"):
            raise OrderError("Only a failed or cancelled order can be retried")
        if order["department"] == "web_studio" and order["prospect_id"]:
            later = [o for o in self.orders.list(department="web_studio", prospect_id=order["prospect_id"]) if o["id"] > order_id and o["status"] in ("done", *OPEN)]
            if later:  # finishing the old one now would replace newer work with older
                raise OrderError("Newer work on this website replaced this order. Request the change or rebuild instead.")
        order = self.orders.set(order_id, "queued", error=None, finished_at=None)
        self.wake(order["department"])
        return order

    def cancel(self, order_id: int) -> dict[str, Any]:
        order = self._require(order_id)
        if order["status"] not in OPEN:
            raise OrderError("This order is already finished")
        if order["status"] == "running" and "publish" in (order["result"].get("timings") or {}):
            raise OrderError("The new version is being put in place right now, so it can no longer be cancelled")
        department = order["department"]
        self.orders.set(order_id, "cancelled", finished_at=_now(), progress="Cancelled by you")
        if self.current[department] == order_id and self._scopes[department] is not None:
            self._scopes[department].cancel()  # type: ignore[union-attr]
        return self._require(order_id)

    def resolve(self, order_id: int) -> dict[str, Any]:
        """The owner did what an order was waiting for (e.g. added contact details): run it again."""
        order = self._require(order_id)
        if order["status"] != "waiting_owner" or order["department"] == "outreach":
            raise OrderError("This order is not waiting for you (drafts are approved in Outreach)")
        order = self.orders.set(order_id, "queued")
        self.wake(order["department"])
        return order

    def _require(self, order_id: int) -> dict[str, Any]:
        order = self.orders.get(order_id)
        if order is None:
            raise KeyError(order_id)
        return order

    # --- the floor at a glance -----------------------------------------------------------------

    def status(self) -> dict[str, Any]:
        board = self.orders.board()
        counts = self.orders.counts()
        now = datetime.now().astimezone()
        stuck = []
        for order in board:
            if order["status"] == "running" and order["started_at"]:
                started = datetime.fromisoformat(order["started_at"].replace("Z", "+00:00"))
                if (now - started).total_seconds() > STUCK_AFTER_MIN * 60:
                    stuck.append(order["id"])
        departments = []
        for d in DEPARTMENTS:
            working = self.orders.get(self.current[d]) if self.current[d] else None
            departments.append(
                {
                    "key": d,
                    "label": DEPARTMENT_LABELS[d],
                    "counts": counts[d],
                    "working_on": working,
                    "auto_handoff": self.profile()["auto_handoff"][d],
                }
            )
        return {
            "running": self.running,
            "departments": departments,
            "orders": board,
            "waiting_owner": [o for o in board if o["status"] == "waiting_owner"],
            "failed": [o for o in board if o["status"] == "failed"],
            "stuck": stuck,
            "drafts_waiting": len(self.drafts.list(status="draft")) + len(self.drafts.list(status="approved")),
        }

    def summary(self) -> str:
        """Plain text for the model (company_status) and the daily briefing."""
        status = self.status()
        lines = []
        for d in status["departments"]:
            c = d["counts"]
            line = f"{d['label']}: {c['queued']} queued, {c['running']} working, {c['waiting_owner']} waiting for the owner, {c['done']} done today, {c['failed']} failed today"
            if d["working_on"]:
                w = d["working_on"]
                line += f" — now: {w['kind_label']} for {w['prospect_name'] or 'the company'} ({w['progress'] or 'starting'})"
            lines.append(line)
        for order in status["waiting_owner"]:
            lines.append(f"Waiting for the owner: #{order['id']} {order['department_label']} · {order['kind_label']} · {order['prospect_name'] or ''} — {order['progress']}")
        for order in status["failed"]:
            lines.append(f"Failed: #{order['id']} {order['department_label']} · {order['kind_label']} · {order['prospect_name'] or ''} — {order['error']}")
        if status["stuck"]:
            lines.append(f"Possibly stuck (working over {STUCK_AFTER_MIN} min): orders {', '.join(map(str, status['stuck']))}")
        if status["drafts_waiting"]:
            lines.append(f"Outreach drafts waiting for the owner's review: {status['drafts_waiting']}")
        return "\n".join(lines)


def _now() -> str:
    from backend.mnemosyne.store import utcnow

    return utcnow()
