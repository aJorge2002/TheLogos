"""The agent loop for a conversation turn.

    model → (tool calls?) → for each call: validate → policy → approval → run → audit → result
          → model again with the results → … until it answers without tools.

A turn always ends with an answer when the model works at all. Work that keeps finding something new
may take many steps (backend/praxis/limits.py); when a limit is reached, or steps bring nothing new
(backend/praxis/ledger.py), the model gets one last call without tools. If that fails too, the reply is
a summary of what was done and found, written from the record.

Each model step is stored as its own assistant message; each tool result as a ``tool``
message, so the whole exchange is part of the conversation history. Events are streamed as
NDJSON (see backend/api/chat.py for the event list).

Cancellation (Stop, closing the window): the current reply is saved as ``cancelled``, a
waiting approval counts as denied and is audited as such, and nothing further runs.
"""

from __future__ import annotations

import json
import logging
import re
import time
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any, AsyncIterator, Awaitable, Callable

import anyio

from backend.mnemosyne import Mnemosyne
from backend.nous import (
    ChatMessage,
    ContextTooSmall,
    GenerationOptions,
    ModelNotFound,
    Provider,
    ProviderError,
    ProviderTimeout,
    ToolCall,
    ToolSpec,
    ToolsNotSupported,
    build_context,
    estimate_messages,
    prompt_budget,
)
from backend.nous.compaction import CompactionFailed, summarise
from backend.nous.context import CHARS_PER_TOKEN, LOW_BUDGET, estimate_text, plan_fold
from backend.nous.metrics import ReplyClock
from backend.nous.priority import ChatFirst
from backend.praxis.approvals import ApprovalBroker
from backend.praxis.files import FileSandbox
from backend.praxis.ledger import Ledger, Repeat, call_key
from backend.praxis.limits import STOP_REASONS, AgentLimits
from backend.praxis.policy import Decision, Permissions, decide, offered_tools
from backend.praxis.safeguards import assess
from backend.praxis.selection import AREAS, MORE_TOOLS, area_of, described, guidance, missing_areas
from backend.praxis.tools import Tool, ToolContext, ToolError, ToolResult, validate_arguments

log = logging.getLogger("logos.agent")

MAX_RESULT_CHARS = 24_000
MIN_RESULT_CHARS = 4_000
HANDED_OVER = (
    "(Note from The Logos, not from the user: the work above has started and runs in the background. Tell the user in one to "
    "three sentences what was started and where to follow it. Do not do the work yourself or write any of it here.)"
)
ASIDE_SHARE = 0.4  # passages added to a request may take this share of the prompt
STEP_SHARE = 0.4  # one step's results may take this share of the prompt: reading them takes the model time
# Providers that are asked a second time could only fail the same way after these.
_NO_RETRY = (ModelNotFound, ToolsNotSupported, ContextTooSmall, ProviderTimeout)
_CALL_AS_TEXT = re.compile(r"<(tool_call|function=[^>]*)>.*?(</\1>|</tool_call>|\Z)", re.S)

ANSWER_NOW = (
    "(Note from The Logos, not from the user: {why}, so no more tools can be used in this reply. Answer the user's "
    "request now from what is above. Give what you found, say plainly what is missing or uncertain, and do not "
    "announce further steps.)"
)


@dataclass
class ToolRuntime:
    tools: list[Tool]
    permissions: Permissions
    broker: ApprovalBroker
    workspace: Path | None = None  # where run_python / run_command run
    library: Any = None  # the Library of Alexandria: readable by file tools, never writable
    images: Any = None  # the image engine, when an image model is installed
    knowledge: Any = None  # indexed Library and vault notes, memories
    plans: Any = None  # plans the model can propose (backend.praxis.planner.Plans)
    conversation_id: int | None = None  # the conversation this turn belongs to
    approval_timeout_s: float | None = None  # how long approvals wait (plans run unattended: longer)
    prospects: Any = None  # the prospect and customer tracker (Agora)
    company: Any = None  # Agora's departments (work orders)
    citations: list[dict[str, Any]] = field(default_factory=list)  # passages cited this turn
    areas: set[str] | None = None  # which tools to describe (backend.praxis.selection); None: all of them
    sandbox: FileSandbox = field(init=False)

    def __post_init__(self) -> None:
        read_only = [str(self.library.folder)] if self.library is not None else []
        self.sandbox = FileSandbox(self.permissions.roots, read_only=read_only)

    @property
    def offered(self) -> list[Tool]:
        return offered_tools(
            self.tools,
            self.permissions,
            images_ready=self.images is not None and self.images.installed,
            available=self.available(),
        )

    def available(self) -> frozenset[str]:
        found = set(self.knowledge.available()) if self.knowledge is not None else set()
        if self.prospects is not None and self.prospects.count():
            found.add("prospects")
        if self.company is not None:
            found.add("company")
        return frozenset(found)

    def context(self) -> ToolContext:
        """What a tool may work with."""
        return ToolContext(
            self.sandbox, self.workspace, self.library, self.images, self.knowledge, self.citations, self.plans,
            self.conversation_id, self.prospects, self.company, self._add_area if self.areas is not None else None,
        )

    def _add_area(self, area: str) -> list[str]:
        if area not in AREAS:
            raise ToolError(f"area must be one of: {', '.join(AREAS)}")
        assert self.areas is not None
        self.areas.add(area)
        added = [tool.name for tool in self.offered if tool.name in AREAS[area][1]]
        if not added:
            raise ToolError(f"Nothing for '{area}' is available: it is not set up, or the user does not allow it")
        return added

    def used(self, name: str) -> None:
        """The model called a permitted tool it had not been told about: describe its area from now on."""
        if self.areas is not None:
            self.areas |= area_of(name)

    def find(self, name: str) -> Tool | None:
        return next((tool for tool in self.offered if tool.name == name), None)

    def specs(self) -> list[ToolSpec] | None:
        """Tool definitions for the model. File tools name the allowed folders: without
        that, models guess paths ("notes", "Documents") that do not exist."""
        roots = [str(root) for root in self.sandbox.roots]
        offered = self.offered
        specs = []
        for tool in offered if self.areas is None else described(offered, self.areas):
            spec = tool.spec()
            if tool.name == MORE_TOOLS:
                missing = missing_areas(offered, self.areas or set())
                about = "; ".join(f"{area}: {what}" for area, what in missing.items())
                spec = ToolSpec(
                    spec.name,
                    f"{spec.description} Areas: {about}.",
                    {**spec.parameters, "properties": {"area": {"type": "string", "enum": list(missing)}}},
                )
            if tool.needs_roots and roots:
                where = (
                    f" The allowed folder is {roots[0]}; paths may be relative to it ('.' is the folder itself)."
                    if len(roots) == 1
                    else f" Allowed folders: {'; '.join(roots)}. Use full paths."
                )
                spec = ToolSpec(spec.name, spec.description + where, spec.parameters)
            elif tool.name == "compose_marketing" and self.library is not None:
                from backend.poiesis.brand import load_brand

                brand = load_brand(self.library.store)
                if brand.name or brand.tagline:
                    about = f" The brand is '{brand.name}'" + (f", tagline '{brand.tagline}'" if brand.tagline else "") + "."
                    spec = ToolSpec(spec.name, spec.description + about, spec.parameters)
            elif tool.risk == "execute" and roots:
                # Code runs in the workspace; relative paths would miss the user's files.
                where = f" The user's allowed folders are {'; '.join(roots)} — use full paths to work with their files."
                spec = ToolSpec(spec.name, spec.description + where, spec.parameters)
            specs.append(spec)
        return specs or None


def with_attachments(history: list[dict[str, Any]], library: Any, vision: bool) -> list[dict[str, Any]]:
    """Tell the model about attached files, and show it the latest images if it can see.

    Every attachment is named in the message text with its library id and path, so any model
    can refer to it (e.g. as a reference image for generate_image). Only the most recent
    message with images carries the images themselves: sending every past image each turn would
    flood the context.
    """
    latest_with_images = next(
        (m["id"] for m in reversed(history) if m["role"] == "user" and any(a.get("kind") == "image" for a in m.get("attachments") or [])),
        None,
    )
    prepared = []
    for message in history:
        attachments = message.get("attachments") or []
        if message["role"] != "user" or not attachments or library is None:
            prepared.append(message)
            continue
        notes, images = [], []
        for attachment in attachments:
            item = library.get(attachment["id"])
            if item is None:
                notes.append(f"[Attached: {attachment['name']} — no longer in the library]")
                continue
            notes.append(f"[Attached: {item['name']} — {item['kind']}, library item {item['id']}, path {item['path']}]")
            if item["kind"] == "image" and message["id"] == latest_with_images:
                if vision:
                    try:
                        images.append(library.image_base64(item))
                    except OSError:
                        notes.append(f"[{item['name']} could not be opened]")
                else:
                    notes.append("[This model cannot see images; it can still use them by library id, e.g. as a reference for generate_image.]")
        text = "\n".join(filter(None, [message["content"].strip(), *notes]))
        prepared.append({**message, "content": text, "images": images})
    return prepared


def _check_request_fits(history: list[dict[str, Any]], budget: int, ctx: int) -> None:
    """The latest request is always sent whole; if it alone cannot fit, say so instead of letting
    the model cut the front of the prompt."""
    latest = next((m for m in reversed(history) if m["role"] == "user"), None)
    if latest is None:
        return
    size = estimate_messages(build_context([latest], system_prompt="", max_messages=1))
    if size > budget:
        raise ContextTooSmall(
            f"This message is too long for the current context size ({ctx} tokens). "
            "Attach it as a file instead, or raise the context size."
        )


def _line(event: dict[str, Any]) -> str:
    return json.dumps(event, ensure_ascii=False) + "\n"


def _clip(text: str, limit: int = MAX_RESULT_CHARS) -> str:
    if len(text) <= limit:
        return text
    return text[:limit] + f"\n[… {len(text) - limit:,} more characters are not shown; for a file or note, read on with offset={limit}]"


def result_limit(ctx: int | None, budget: int | None, calls: int) -> int:
    """How long one tool result may be: a step's results together take at most STEP_SHARE of the prompt."""
    if ctx is None or budget is None:
        return MAX_RESULT_CHARS
    share = int(max(budget, 0) * STEP_SHARE * CHARS_PER_TOKEN / max(calls, 1))
    return min(MAX_RESULT_CHARS, max(MIN_RESULT_CHARS // min(calls, 3), share))


def _answer_in(text: str) -> bool:
    """Is there an answer in what the model wrote? Tool calls written out as text are none."""
    return bool(_CALL_AS_TEXT.sub("", text).strip())


@dataclass
class Prepared:
    """What a reply needs that takes time to find out; looked up after the reply has visibly started."""

    system_prompt: str
    aside: str = ""  # passages for this request (sent with it, not in the system prompt)
    vision: bool = False
    ctx: int | None = None


@dataclass
class _Ran:
    """The outcome of one tool call."""

    result: str
    outcome: str = "ok"  # ok | error | denied
    error: str | None = None
    produced: list[dict[str, Any]] = field(default_factory=list)
    final: bool = False  # trying the same call again cannot help
    duration_ms: int = 0


async def run_turn(
    *,
    store: Mnemosyne,
    provider: Provider,
    model: str,
    options: GenerationOptions,
    conversation_id: int,
    assistant: dict[str, Any],
    start_event: dict[str, Any],
    system_prompt: str,
    max_messages: int,
    runtime: ToolRuntime | None,
    vision: bool = False,
    ctx: int | None = None,
    limits: AgentLimits = AgentLimits(),
    prepare: Callable[[], Awaitable[Prepared]] | None = None,
    turns: ChatFirst | None = None,
    background: bool = False,
) -> AsyncIterator[str]:
    """One reply. With ``ctx`` (the context size the model runs at) every prompt is fitted to
    it: older tool results are shortened and, when the chat is still too big, older messages are
    folded into a stored summary first (compaction). Without it, the last ``max_messages`` are sent.
    ``prepare`` supplies the prompt's slower parts once the reply has started. With ``turns``, a
    ``background`` reply lets chats go first (event ``waiting``, with the seconds it lost)."""
    current_id: int = assistant["id"]
    content: list[str] = []
    thinking: list[str] = []
    open_reply = True  # the current assistant message is still being written
    tainted = False
    aside = ""
    warned_low = False
    compaction_failed = False  # one failed summary per turn is enough; then leave the oldest out
    clock: ReplyClock | None = None  # times the model step being written
    ledger = Ledger(limits)
    steps = 0  # model calls that used tools
    waited = 0.0  # seconds spent waiting for the owner
    retried = False  # one more try per turn after the model failed or said nothing
    think = options.think
    use_tools = True
    stopped: str | None = None  # which limit ended the looking (STOP_REASONS)
    handed_over = False  # work now runs in the background: only say so
    first_prompt = True
    holding = False  # this chat has the graphics chip; background replies wait

    def save(**fields: Any) -> dict[str, Any] | None:
        cited = list(runtime.citations) if runtime and runtime.citations else None
        return store.update_message(
            current_id, content="".join(content), thinking="".join(thinking) or None, citations=cited, **fields
        )

    def measured(reported: dict[str, Any]) -> dict[str, Any] | None:
        found = clock.metrics(reported) if clock else {}
        if stopped:
            found["stopped"] = stopped
        return found or None

    def audit(call: ToolCall, tool: Tool | None, **fields: Any) -> None:
        store.append_audit(
            tool=call.name,
            arguments=call.arguments,
            risk=tool.risk if tool else None,
            conversation_id=conversation_id,
            message_id=current_id,
            **fields,
        )

    async def execute(call: ToolCall, tool: Tool, decided_by: str, limit: int) -> _Ran:
        """Run one allowed call within its time limit, and record it."""
        decision = "approved" if decided_by == "user" else "allowed"
        started = time.monotonic()
        try:
            with anyio.fail_after(tool.timeout_s):
                output = await tool.run(call.arguments, runtime.context())  # type: ignore[union-attr]
            if isinstance(output, ToolResult):
                ran = _Ran(_clip(output.text, limit), produced=output.attachments)
            else:
                ran = _Ran(_clip(output, limit))
        except ToolError as exc:
            ran = _Ran(f"Error: {exc}", "error", str(exc), final=True)
        except TimeoutError:
            ran = _Ran(f"Error: '{tool.name}' timed out after {tool.timeout_s:g} s.", "error", "timed out")
        except Exception as exc:  # a tool bug must not end the conversation
            log.exception("Tool %s failed", tool.name)
            ran = _Ran(f"Error: '{tool.name}' failed unexpectedly.", "error", repr(exc))
        except BaseException:  # stopped while the tool was running
            with anyio.CancelScope(shield=True):
                audit(
                    call, tool, decision=decision, decided_by=decided_by, status="error",
                    error="cancelled while running", duration_ms=int((time.monotonic() - started) * 1000),
                )
            raise
        ran.duration_ms = int((time.monotonic() - started) * 1000)
        return ran

    def audit_run(call: ToolCall, tool: Tool, decided_by: str, ran: _Ran) -> None:
        audit(
            call, tool, decision="approved" if decided_by == "user" else "allowed", decided_by=decided_by,
            status="ok" if ran.outcome == "ok" else "error", result=ran.result if ran.outcome == "ok" else None,
            error=ran.error, duration_ms=ran.duration_ms,
        )

    def judge(call: ToolCall, tool: Tool) -> Decision:
        return decide(
            tool,
            runtime.permissions,  # type: ignore[union-attr]
            tainted=tainted,
            danger=assess(tool.name, call.arguments, runtime.sandbox),  # type: ignore[union-attr]
            granted=runtime.broker.granted(conversation_id, tool.name),  # type: ignore[union-attr]
        )

    async def read_ahead(calls: list[ToolCall], limit: int) -> dict[str, tuple[Tool, str, _Ran]]:
        """Run the step's leading reads side by side: they change nothing, so their order does not matter.
        Anything that asks, changes something or repeats is left to the ordinary, one-by-one path."""
        ready: list[tuple[ToolCall, Tool, str]] = []
        keys: set[str] = set()
        for call in calls:
            tool = runtime.find(call.name) if runtime else None
            if tool is None or tool.risk != "read" or _invalid(tool, call) or ledger.repeat(call, set()):
                break
            decision = judge(call, tool)
            if decision.mode != "allow" or call_key(call) in keys:
                break
            keys.add(call_key(call))
            ready.append((call, tool, decision.by))
        if len(ready) < 2:
            return {}
        done: dict[str, tuple[Tool, str, _Ran]] = {}

        async def one(call: ToolCall, tool: Tool, by: str) -> None:
            done[call.id] = (tool, by, await execute(call, tool, by, limit))

        try:
            async with anyio.create_task_group() as group:
                for item in ready:
                    group.start_soon(one, *item)
        except BaseException:  # stopped: what had already finished was run, and is recorded as such
            with anyio.CancelScope(shield=True):
                for call, tool, by in ready:
                    if call.id in done:
                        audit_run(call, tool, by, done[call.id][2])
            raise
        return done

    try:
        if turns is not None and not background:
            turns.enter()
            holding = True
        yield _line(start_event)
        if prepare is not None:
            prepared = await prepare()
            system_prompt, aside, vision, ctx = prepared.system_prompt, prepared.aside, prepared.vision, prepared.ctx
        turn_started = time.monotonic()
        while True:
            while background and turns is not None and turns.busy:
                await anyio.sleep(0.5)
                yield _line({"type": "waiting", "seconds": 0.5})
            content, thinking = [], []
            calls: list[ToolCall] = []
            stats: dict[str, Any] = {}
            specs = runtime.specs() if runtime and use_tools else None
            prompt = "\n\n".join(p for p in (system_prompt.strip(), guidance(s.name for s in specs or [])) if p)
            library = runtime.library if runtime else None
            history = with_attachments(store.get_messages(conversation_id), library, vision)
            budget: int | None = None
            if ctx is None:
                context = build_context(history, system_prompt=prompt, max_messages=max_messages, aside=aside)
            else:
                budget = prompt_budget(ctx, specs)
                if budget < LOW_BUDGET and not warned_low:
                    warned_low = True
                    yield _line({"type": "notice", "text": f"Context size {ctx} is too small for the tools and memories; raise it in Settings."})
                if first_prompt and budget >= LOW_BUDGET:  # below it, the notice explains instead
                    _check_request_fits(history, budget, ctx)
                if first_prompt and aside and estimate_text(aside) > max(budget, 0) * ASIDE_SHARE:
                    aside = ""  # a small context has no room for passages nobody asked for
                    runtime.citations.clear()  # type: ignore[union-attr]
                summary = store.latest_summary(conversation_id)
                plan = plan_fold(history, system_prompt=prompt, max_messages=max_messages, summary=summary, budget=budget)
                if plan is not None and not compaction_failed:
                    yield _line({"type": "notice", "text": "Condensing earlier messages…"})
                    try:
                        text = await summarise(
                            provider,
                            model,
                            ctx=ctx,
                            num_ctx=options.num_ctx,  # exactly what the reply sends: no model reload
                            previous=summary["content"] if summary else None,
                            messages=plan.fold,
                        )
                    except CompactionFailed as exc:
                        compaction_failed = True
                        log.warning("Could not condense conversation %s (%s): %s", conversation_id, plan.reason, exc.reason)
                        yield _line({"type": "notice", "text": "Could not condense earlier messages; the oldest were left out."})
                    else:
                        summary = store.add_summary(
                            conversation_id,
                            through_message_id=plan.fold[-1]["id"],
                            content=text,
                            folded_count=len(plan.fold),
                            provider=provider.id,
                            model=model,
                        )
                        yield _line({"type": "compacted", "summary": summary})
                context = build_context(
                    history, system_prompt=prompt, max_messages=max_messages, summary=summary, budget=budget, aside=aside
                )
            first_prompt = False
            whole = {m["tool_call_id"]: len(m["content"]) for m in history if m["role"] == "tool"}
            shown = {m.tool_call_id: len(m.content) for m in context if m.role == "tool"}
            shortened = {call_id for call_id, size in whole.items() if shown.get(call_id) != size}
            if stopped:
                context = [*context, ChatMessage("user", ANSWER_NOW.format(why=_why(stopped, steps)))]
            elif handed_over:
                context = [*context, ChatMessage("user", HANDED_OVER)]

            upstream = provider.stream_chat(model, context, replace(options, think=think), tools=specs)
            clock = ReplyClock(ctx)
            failure: ProviderError | None = None
            rambling = gave_way = False
            thought = 0
            try:
                async for event in upstream:
                    if background and turns is not None and turns.active and not content and not calls and event.type != "done":
                        gave_way = True
                        break
                    clock.saw(event.type)
                    if event.type == "content":
                        content.append(event.text)
                        yield _line({"type": "delta", "text": event.text})
                    elif event.type == "thinking":
                        thinking.append(event.text)
                        thought += len(event.text)
                        yield _line({"type": "thinking", "text": event.text})
                        if limits.max_thinking_chars is not None and thought > limits.max_thinking_chars and not content and think is not False:
                            rambling = True
                            break
                    elif event.type == "tool_call" and event.tool_call is not None:
                        calls.append(event.tool_call)
                        yield _line({"type": "tool_call", "tool_call": event.tool_call.as_dict(), "message_id": current_id})
                    elif event.type == "done":
                        stats = event.stats or {}
            except ToolsNotSupported:
                if specs is None or content or calls:
                    raise
                # This model cannot use tools: answer without them instead of failing.
                log.info("Model %s does not support tools; continuing without them", model)
                use_tools = False
                yield _line({"type": "notice", "text": f"{model} cannot use tools, so it is answering without them."})
                continue
            except ProviderError as exc:
                failure = exc
            finally:
                with anyio.CancelScope(shield=True):
                    await upstream.aclose()

            if gave_way:
                yield _line({"type": "waiting", "seconds": round(clock.elapsed(), 1)})
                continue
            if rambling:
                # Seen live: thousands of words of reasoning before (or instead of) an answer.
                think = False
                yield _line({"type": "notice", "text": "The reasoning went on for long, so the model was asked to answer now."})
                continue

            if failure is not None:
                if content or calls or (retried and not ledger.entries):
                    raise failure
                if not retried and not isinstance(failure, _NO_RETRY):
                    retried = True
                    log.info("Model call failed (%s); trying once more", failure)
                    yield _line({"type": "notice", "text": "The model did not respond properly; trying once more."})
                    await anyio.sleep(limits.retry_delay_s)
                    continue
                if not ledger.entries:
                    raise failure

            if failure is None and calls and use_tools:
                pass  # tools to run, below
            elif failure is None and _answer_in("".join(content)):
                final = save(status="complete", stats=measured(stats))
                open_reply = False
                yield _line({"type": "done", "message": final, "content": "".join(content), "tool_calls": [], "stats": stats})
                return
            elif failure is None and not retried and stopped is None:
                # Seen live: a model reasons, then emits a tool call Ollama cannot parse, leaving no answer
                # and no call. Ask once more, without tools and without the reasoning.
                retried, use_tools, think = True, False, False
                yield _line({"type": "notice", "text": "The model said nothing; asking it to answer without tools."})
                continue
            elif ledger.entries:
                why = str(failure).rstrip(".") if failure else "the model wrote no answer"
                content = [ledger.summary(why)]
                final = save(status="complete", stats=measured(stats))
                open_reply = False
                yield _line({"type": "delta", "text": content[0]})
                yield _line({"type": "done", "message": final, "content": content[0], "tool_calls": [], "stats": stats, "fallback": True, "detail": why})
                return
            else:
                final = save(
                    status="error",
                    error="The model ended without a reply (it may have attempted a tool call that "
                    "could not be read). Try again, rephrase, or choose another model.",
                )
                open_reply = False
                yield _line({"type": "done", "message": final, "content": "".join(content), "tool_calls": [], "stats": stats})
                return

            save(status="complete", tool_calls=[call.as_dict() for call in calls], stats=measured(stats))
            open_reply = False
            steps += 1
            limit = result_limit(ctx, budget, len(calls))
            ahead = await read_ahead(calls, limit)

            for call in calls:
                tool = runtime.find(call.name) if runtime else None
                again: Repeat | None = None
                if call.id in ahead:
                    tool, by, ran = ahead[call.id]
                    audit_run(call, tool, by, ran)
                elif tool is None:
                    ran = _Ran(f"Error: no tool named '{call.name}' is available.", "error", "unknown tool", final=True)
                    audit(call, None, decision="blocked", decided_by="policy", status="skipped", error=ran.error)
                elif again := ledger.repeat(call, shortened):
                    ran = _Ran(again.result, again.outcome, None if again.outcome == "ok" else again.note)
                    audit(call, tool, decision=again.decision, decided_by="policy", status="skipped", error=again.note)
                elif invalid := _invalid(tool, call):
                    ran = _Ran(f"Error: {invalid}", "error", invalid, final=True)
                    audit(call, tool, decision="blocked", decided_by="policy", status="skipped", error=invalid)
                else:
                    decision = judge(call, tool)
                    approved, decided_by = decision.mode == "allow", decision.by
                    if decision.mode == "ask":
                        asked_at = time.monotonic()
                        if holding:  # the owner is thinking, the model is not
                            turns.leave()  # type: ignore[union-attr]
                            holding = False
                        pending = runtime.broker.open(  # type: ignore[union-attr]
                            tool=tool.name,
                            arguments=call.arguments,
                            risk=tool.risk,
                            reason=decision.reason,
                            tool_call_id=call.id,
                            conversation_id=conversation_id,
                            kind=decision.kind,
                            timeout_s=runtime.approval_timeout_s,  # type: ignore[union-attr]
                        )
                        try:
                            # Stopping can land on this yield or during the wait: both count.
                            yield _line({"type": "approval_required", "approval": pending.public()})
                            approved, decided_by = await runtime.broker.wait(pending)  # type: ignore[union-attr]
                        except BaseException:
                            runtime.broker.discard(pending.id)  # type: ignore[union-attr]
                            with anyio.CancelScope(shield=True):
                                audit(call, tool, decision="denied", decided_by="cancelled", status="skipped")
                            raise
                        waited += time.monotonic() - asked_at
                        if turns is not None and not background:
                            turns.enter()
                            holding = True
                        yield _line(
                            {"type": "approval_resolved", "approval_id": pending.id, "approved": approved, "decided_by": decided_by}
                        )
                    if approved:
                        ran = await execute(call, tool, decided_by, limit)
                        audit_run(call, tool, decided_by, ran)
                    else:
                        why = {"timeout": "No answer was given in time", "user": "The user denied this action"}.get(
                            decided_by, "Your permission settings do not allow this action"
                        )
                        ran = _Ran(f"{why}; '{tool.name}' was not run.", "denied", why)
                        audit(call, tool, decision="denied", decided_by=decided_by, status="skipped")

                if tool is not None and runtime is not None:
                    runtime.used(tool.name)
                if again is not None:
                    ledger.repeated()
                else:
                    ledger.record(call, tool, ran.outcome, ran.result, final=ran.final)
                    if tool is not None and tool.untrusted_output and ran.outcome == "ok":
                        tainted = True
                tool_message = store.add_message(
                    conversation_id,
                    "tool",
                    ran.result,
                    status="complete" if ran.outcome == "ok" else "error",
                    tool_call_id=call.id,
                    tool_name=call.name,
                    attachments=ran.produced or None,
                )
                if ran.error:
                    tool_message = store.update_message(tool_message["id"], error=ran.error)
                yield _line(
                    {"type": "tool_result", "tool_call_id": call.id, "tool": call.name, "status": ran.outcome, "message": tool_message}
                )
                if tool is not None and tool.hands_off and ran.outcome == "ok":
                    # Seen live: after handing work to the departments the model polled processes and listed
                    # folders, and never answered. The work runs in the background; there is nothing to
                    # check yet, so the next step is the answer.
                    use_tools, think, handed_over = False, False, True
            ledger.end_step()

            if use_tools:
                if steps >= limits.max_steps:
                    stopped = "steps"
                elif time.monotonic() - turn_started - waited >= limits.max_seconds:
                    stopped = "time"
                elif ledger.stuck:
                    stopped = "no_progress"
                if stopped:
                    log.info("Conversation %s: answering now (%s after %d steps)", conversation_id, stopped, steps)
                    use_tools, think = False, False
            # The model now continues with the results, as a new assistant message.
            next_reply = store.add_message(
                conversation_id, "assistant", "", status="streaming", provider=provider.id, model=model
            )
            current_id, content, thinking, open_reply, clock = next_reply["id"], [], [], True, None
            yield _line({"type": "assistant_message", "message": next_reply, "final": not use_tools})
    except ProviderError as exc:
        message = save(status="error", error=str(exc))
        open_reply = False
        yield _line({"type": "error", "detail": str(exc), "status": exc.status_code, "code": exc.code, "message": message})
    except Exception as exc:
        log.exception("Unexpected error in agent turn")
        message = save(status="error", error=f"Internal error: {exc}")
        open_reply = False
        yield _line({"type": "error", "detail": f"Internal error: {exc}", "status": 500, "code": "internal_error", "message": message})
    finally:
        if holding:
            turns.leave()  # type: ignore[union-attr]
        if open_reply:
            save(status="cancelled", stats=clock.metrics({}) if clock else None)
            log.info("Turn cancelled by client")


def _why(stopped: str, steps: int) -> str:
    return STOP_REASONS[stopped].format(steps=steps)


def _invalid(tool: Tool, call: ToolCall) -> str | None:
    try:
        validate_arguments(tool, call.arguments)
    except ToolError as exc:
        return str(exc)
    return None
