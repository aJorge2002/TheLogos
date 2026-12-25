"""The agent loop for a conversation turn.

    model → (tool calls?) → for each call: validate → policy → approval → run → audit → result
          → model again with the results → … until it answers without tools (or a step limit).

Each model step is stored as its own assistant message; each tool result as a ``tool``
message, so the whole exchange is part of the conversation history. Events are streamed as
NDJSON (see backend/api/chat.py for the event list).

Cancellation (Stop, closing the window): the current reply is saved as ``cancelled``, a
waiting approval counts as denied and is audited as such, and nothing further runs.
"""

from __future__ import annotations

import json
import logging
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, AsyncIterator

import anyio

from backend.mnemosyne import Mnemosyne
from backend.nous import (
    ContextTooSmall,
    GenerationOptions,
    Provider,
    ProviderError,
    ToolCall,
    ToolSpec,
    ToolsNotSupported,
    build_context,
    estimate_messages,
    prompt_budget,
)
from backend.nous.compaction import CompactionFailed, summarise
from backend.nous.context import LOW_BUDGET, plan_fold
from backend.nous.metrics import ReplyClock
from backend.praxis.approvals import ApprovalBroker
from backend.praxis.files import FileSandbox
from backend.praxis.policy import Permissions, decide, offered_tools
from backend.praxis.safeguards import assess
from backend.praxis.tools import Tool, ToolContext, ToolError, ToolResult, validate_arguments

log = logging.getLogger("logos.agent")

MAX_STEPS = 8
TOOL_TIMEOUT_S = 30
MAX_RESULT_CHARS = 24_000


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

    def find(self, name: str) -> Tool | None:
        return next((tool for tool in self.offered if tool.name == name), None)

    def specs(self) -> list[ToolSpec] | None:
        """Tool definitions for the model. File tools name the allowed folders: without
        that, models guess paths ("notes", "Documents") that do not exist."""
        roots = [str(root) for root in self.sandbox.roots]
        specs = []
        for tool in self.offered:
            spec = tool.spec()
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


def _clip(text: str) -> str:
    if len(text) <= MAX_RESULT_CHARS:
        return text
    return text[:MAX_RESULT_CHARS] + f"\n[… result truncated to {MAX_RESULT_CHARS:,} characters]"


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
) -> AsyncIterator[str]:
    """One reply. With ``ctx`` (the context size the model runs at) every prompt is fitted to
    it: older tool results are shortened and, when the chat is still too big, older messages are
    folded into a stored summary first (compaction). Without it, the last ``max_messages`` are sent."""
    current_id: int = assistant["id"]
    content: list[str] = []
    thinking: list[str] = []
    open_reply = True  # the current assistant message is still being written
    tainted = False
    specs = runtime.specs() if runtime else None
    warned_low = False
    compaction_failed = False  # one failed summary per turn is enough; then leave the oldest out
    clock: ReplyClock | None = None  # times the model step being written

    def save(**fields: Any) -> dict[str, Any] | None:
        cited = list(runtime.citations) if runtime and runtime.citations else None
        return store.update_message(
            current_id, content="".join(content), thinking="".join(thinking) or None, citations=cited, **fields
        )

    def audit(call: ToolCall, tool: Tool | None, **fields: Any) -> None:
        store.append_audit(
            tool=call.name,
            arguments=call.arguments,
            risk=tool.risk if tool else None,
            conversation_id=conversation_id,
            message_id=current_id,
            **fields,
        )

    try:
        yield _line(start_event)
        for step in range(MAX_STEPS):
            content, thinking = [], []
            calls: list[ToolCall] = []
            stats: dict[str, Any] = {}
            library = runtime.library if runtime else None
            history = with_attachments(store.get_messages(conversation_id), library, vision)
            if ctx is None:
                context = build_context(history, system_prompt=system_prompt, max_messages=max_messages)
            else:
                budget = prompt_budget(ctx, specs)
                if budget < LOW_BUDGET and not warned_low:
                    warned_low = True
                    yield _line({"type": "notice", "text": f"Context size {ctx} is too small for the tools and memories; raise it in Settings."})
                if step == 0 and budget >= LOW_BUDGET:  # below it, the notice explains instead
                    _check_request_fits(history, budget, ctx)
                summary = store.latest_summary(conversation_id)
                plan = plan_fold(history, system_prompt=system_prompt, max_messages=max_messages, summary=summary, budget=budget)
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
                    history, system_prompt=system_prompt, max_messages=max_messages, summary=summary, budget=budget
                )

            upstream = provider.stream_chat(model, context, options, tools=specs)
            clock = ReplyClock(ctx)
            try:
                async for event in upstream:
                    clock.saw(event.type)
                    if event.type == "content":
                        content.append(event.text)
                        yield _line({"type": "delta", "text": event.text})
                    elif event.type == "thinking":
                        thinking.append(event.text)
                        yield _line({"type": "thinking", "text": event.text})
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
                specs = None
                yield _line({"type": "notice", "text": f"{model} cannot use tools, so it is answering without them."})
                continue
            finally:
                with anyio.CancelScope(shield=True):
                    await upstream.aclose()

            if not calls:
                if "".join(content).strip():
                    final = save(status="complete", stats=clock.metrics(stats))
                else:
                    # Seen live: a model reasons, then emits a tool call Ollama cannot parse,
                    # leaving no answer and no call. Explain it rather than show a blank reply.
                    final = save(
                        status="error",
                        error="The model ended without a reply (it may have attempted a tool call that "
                        "could not be read). Try again, rephrase, or choose another model.",
                    )
                open_reply = False
                yield _line({"type": "done", "message": final, "content": "".join(content), "tool_calls": [], "stats": stats})
                return

            save(status="complete", tool_calls=[call.as_dict() for call in calls], stats=clock.metrics(stats))
            open_reply = False
            handed_off = False

            for call in calls:
                tool = runtime.find(call.name) if runtime else None
                result, outcome, error = "", "ok", None
                produced: list[dict[str, Any]] = []

                if tool is None:
                    result, outcome, error = f"Error: no tool named '{call.name}' is available.", "error", "unknown tool"
                    audit(call, None, decision="blocked", decided_by="policy", status="skipped", error=error)
                else:
                    try:
                        validate_arguments(tool, call.arguments)
                        invalid = None
                    except ToolError as exc:
                        invalid = str(exc)
                    if invalid:
                        result, outcome, error = f"Error: {invalid}", "error", invalid
                        audit(call, tool, decision="blocked", decided_by="policy", status="skipped", error=invalid)
                    else:
                        decision = decide(
                            tool,
                            runtime.permissions,  # type: ignore[union-attr]
                            tainted=tainted,
                            danger=assess(tool.name, call.arguments, runtime.sandbox),  # type: ignore[union-attr]
                            granted=runtime.broker.granted(conversation_id, tool.name),  # type: ignore[union-attr]
                        )
                        approved, decided_by = decision.mode == "allow", decision.by
                        if decision.mode == "ask":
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
                            yield _line(
                                {"type": "approval_resolved", "approval_id": pending.id, "approved": approved, "decided_by": decided_by}
                            )

                        if not approved:
                            why = {"timeout": "No answer was given in time", "user": "The user denied this action"}.get(
                                decided_by, "Your permission settings do not allow this action"
                            )
                            result, outcome, error = f"{why}; '{tool.name}' was not run.", "denied", why
                            audit(call, tool, decision="denied", decided_by=decided_by, status="skipped")
                        else:
                            started = time.monotonic()
                            try:
                                with anyio.fail_after(tool.timeout_s):
                                    output = await tool.run(call.arguments, ToolContext(runtime.sandbox, runtime.workspace, runtime.library, runtime.images, runtime.knowledge, runtime.citations, runtime.plans, runtime.conversation_id, runtime.prospects, runtime.company))  # type: ignore[union-attr]
                                    if isinstance(output, ToolResult):
                                        result, produced = _clip(output.text), output.attachments
                                    else:
                                        result = _clip(output)
                                if tool.untrusted_output:
                                    tainted = True
                            except ToolError as exc:
                                result, outcome, error = f"Error: {exc}", "error", str(exc)
                            except TimeoutError:
                                result, outcome, error = f"Error: '{tool.name}' timed out.", "error", "timed out"
                            except Exception as exc:  # a tool bug must not end the conversation
                                log.exception("Tool %s failed", tool.name)
                                result, outcome, error = f"Error: '{tool.name}' failed unexpectedly.", "error", repr(exc)
                            except BaseException:  # stopped while the tool was running
                                with anyio.CancelScope(shield=True):
                                    audit(
                                        call,
                                        tool,
                                        decision="approved" if decided_by == "user" else "allowed",
                                        decided_by=decided_by,
                                        status="error",
                                        error="cancelled while running",
                                        duration_ms=int((time.monotonic() - started) * 1000),
                                    )
                                raise
                            audit(
                                call,
                                tool,
                                decision="approved" if decided_by == "user" else "allowed",
                                decided_by=decided_by,
                                status="ok" if outcome == "ok" else "error",
                                result=result if outcome == "ok" else None,
                                error=error,
                                duration_ms=int((time.monotonic() - started) * 1000),
                            )

                tool_message = store.add_message(
                    conversation_id,
                    "tool",
                    result,
                    status="complete" if outcome == "ok" else "error",
                    tool_call_id=call.id,
                    tool_name=call.name,
                    attachments=produced or None,
                )
                if error:
                    tool_message = store.update_message(tool_message["id"], error=error)
                yield _line(
                    {"type": "tool_result", "tool_call_id": call.id, "tool": call.name, "status": outcome, "message": tool_message}
                )
                handed_off = handed_off or (tool is not None and tool.hands_off and outcome == "ok")

            if handed_off:
                # Seen live: after handing work to the departments the model polled processes and
                # listed folders until the step limit, and never answered. The work runs in the
                # background; there is nothing to check yet, so the next step is the answer.
                specs = None
            # The model now continues with the results, as a new assistant message.
            next_reply = store.add_message(
                conversation_id, "assistant", "", status="streaming", provider=provider.id, model=model
            )
            current_id, content, thinking, open_reply, clock = next_reply["id"], [], [], True, None
            yield _line({"type": "assistant_message", "message": next_reply})

        message = save(status="error", error=f"Stopped after {MAX_STEPS} tool steps")
        open_reply = False
        yield _line(
            {"type": "error", "detail": f"Stopped after {MAX_STEPS} tool steps without a final answer.", "status": 500, "code": "step_limit", "message": message}
        )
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
        if open_reply:
            save(status="cancelled", stats=clock.metrics({}) if clock else None)
            log.info("Turn cancelled by client")
