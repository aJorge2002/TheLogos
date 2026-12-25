"""Streaming chat.

Both endpoints stream NDJSON events (one JSON object per line):

    {"type": "start", ...}                     metadata about the reply
    {"type": "thinking", "text": "..."}        reasoning tokens (reasoning models only)
    {"type": "delta", "text": "..."}           answer tokens
    {"type": "tool_call", "tool_call": {...}}  the model asks for a tool
    {"type": "done", "message": {...}, "tool_calls": [...], "stats": {...}}

Conversations additionally run tools through Praxis (backend/praxis/agent.py):

    {"type": "approval_required", "approval": {...}}     waiting for the user
    {"type": "approval_resolved", "approval_id", "approved", "decided_by"}
    {"type": "tool_result", "tool_call_id", "tool", "status", "message": {...}}
    {"type": "assistant_message", "message": {...}}      the model continues
    {"type": "notice", "text": "..."}                    e.g. the model cannot use tools
    {"type": "waiting", "seconds": 0.5}                  background work only: a chat goes first
    {"type": "error", "detail": "...", "status": 503, "code": "..."}

Cancellation: when the client disconnects (e.g. the user presses Stop), Starlette
cancels the response. The generator closes the upstream provider stream — which
stops generation in Ollama — and persists the partial reply as ``cancelled``.

The stateless /api/chat only reports tool calls to its caller and never executes them.
Conversations execute them, but only through Praxis: policy, approval and audit.
"""

from __future__ import annotations

import json
import logging
from typing import Any, AsyncIterator, Callable

import anyio
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import StreamingResponse

from backend.api.deps import get_registry, get_store
from backend.mnemosyne import Mnemosyne
from backend.mnemosyne.knowledge import citation, passages_prompt
from backend.mnemosyne.store import DEFAULT_TITLE
from backend.nous import (
    ChatMessage,
    GenerationOptions,
    Provider,
    ProviderError,
    ProviderRegistry,
    ToolCall,
    ToolSpec,
)
from backend.nous.base import new_tool_call_id
from backend.praxis import load_permissions
from backend.praxis.agent import Prepared, ToolRuntime, run_turn
from backend.praxis.limits import AgentLimits
from backend.praxis.selection import areas_for, names_a_place, simple, small_talk
from backend.schemas import ChatRequest, SendMessageRequest
from backend.services import load_settings, resolve_model

log = logging.getLogger("logos.chat")
router = APIRouter(prefix="/api", tags=["chat"])

NDJSON = "application/x-ndjson"
STREAM_HEADERS = {"Cache-Control": "no-cache", "X-Accel-Buffering": "no"}

Persist = Callable[..., dict[str, Any] | None]


def _line(event: dict[str, Any]) -> str:
    return json.dumps(event, ensure_ascii=False) + "\n"


async def stream_reply(
    provider: Provider,
    model: str,
    context: list[ChatMessage],
    options: GenerationOptions,
    start_event: dict[str, Any],
    persist: Persist | None = None,
    tools: list[ToolSpec] | None = None,
) -> AsyncIterator[str]:
    """Relay a provider stream as NDJSON events; persist the outcome if asked."""
    content: list[str] = []
    thinking: list[str] = []
    tool_calls: list[dict[str, Any]] = []
    state = "streaming"

    def save(**fields: Any) -> dict[str, Any] | None:
        if persist is None:
            return None
        return persist(content="".join(content), thinking="".join(thinking) or None, **fields)

    upstream = provider.stream_chat(model, context, options, tools=tools)
    try:
        yield _line(start_event)
        stats: dict[str, Any] = {}
        async for event in upstream:
            if event.type == "content":
                content.append(event.text)
                yield _line({"type": "delta", "text": event.text})
            elif event.type == "thinking":
                thinking.append(event.text)
                yield _line({"type": "thinking", "text": event.text})
            elif event.type == "tool_call" and event.tool_call is not None:
                tool_calls.append(event.tool_call.as_dict())
                yield _line({"type": "tool_call", "tool_call": event.tool_call.as_dict()})
            elif event.type == "done":
                stats = event.stats or {}
        state = "complete"
        message = save(status="complete")
        yield _line(
            {"type": "done", "message": message, "content": "".join(content), "tool_calls": tool_calls, "stats": stats}
        )
    except ProviderError as exc:
        state = "error"
        message = save(status="error", error=str(exc))
        yield _line(
            {"type": "error", "detail": str(exc), "status": exc.status_code, "code": exc.code, "message": message}
        )
    except Exception as exc:  # never leave the client without a terminal event
        state = "error"
        log.exception("Unexpected error while streaming")
        message = save(status="error", error=f"Internal error: {exc}")
        yield _line({"type": "error", "detail": f"Internal error: {exc}", "status": 500, "code": "internal_error", "message": message})
    finally:
        with anyio.CancelScope(shield=True):
            await upstream.aclose()  # closes the upstream HTTP stream -> stops generation
        if state == "streaming":
            save(status="cancelled")
            log.info("Generation cancelled by client")


async def resolve_ctx(provider: Provider, model: str, options: GenerationOptions) -> int:
    """The context size a reply runs at: the setting (or a department's larger one), else the
    model's own ``num_ctx``, else the provider's usual default."""
    if options.num_ctx:
        return options.num_ctx
    reader = getattr(provider, "context_length", None)
    if reader is not None:
        try:
            found = await reader(model)
        except Exception:  # discovery must never block a conversation
            found = None
        if found:
            return found
    return 4096 if getattr(provider, "kind", "") == "ollama" else 8192


async def _capabilities(provider: Provider, model: str) -> set[str]:
    try:
        return await provider.capabilities(model)
    except Exception:  # capability discovery must never block a conversation
        return set()


def _title_from(content: str) -> str:
    first_line = " ".join(content.strip().splitlines()[0].split()) if content.strip() else ""
    return first_line if len(first_line) <= 60 else first_line[:59].rstrip() + "…"


@router.post("/conversations/{conversation_id}/messages")
async def send_message(
    conversation_id: int,
    body: SendMessageRequest,
    request: Request,
    store: Mnemosyne = Depends(get_store),
    registry: ProviderRegistry = Depends(get_registry),
) -> StreamingResponse:
    """Send a message; the reply (and any tool use, via Praxis) streams back as NDJSON."""
    return await converse(
        request,
        body,
        registry,
        store=store,
        settings_store=store,
        conversation_id=conversation_id,
        library=request.app.state.library,
        workspace=request.app.state.workspace,
        tools=request.app.state.tools,
    )


async def converse(
    request: Request,
    body: SendMessageRequest,
    registry: ProviderRegistry,
    *,
    store: Any,
    settings_store: Mnemosyne,
    conversation_id: int,
    library: Any,
    workspace: Any,
    tools: list[Any],
) -> StreamingResponse:
    """One conversation turn. ``store`` holds the conversation (the real database, or an incognito
    chat's throwaway one); settings and permissions always come from ``settings_store``."""
    conversation = store.get_conversation(conversation_id)
    if conversation is None:
        raise HTTPException(status_code=404, detail=f"Conversation {conversation_id} not found")
    attached = []
    for item_id in body.attachments:
        item = library.get(item_id)
        if item is None:
            raise HTTPException(status_code=422, detail=f"Attachment {item_id} is not in the library")
        attached.append(library.attachment(item))
    if not body.content.strip() and not attached:
        raise HTTPException(status_code=422, detail="Message must not be blank")

    settings = load_settings(settings_store)
    provider, model = await resolve_model(registry, settings, body.provider, body.model)
    turn = await begin_turn(
        request.app,
        store=store,
        settings_store=settings_store,
        conversation=conversation,
        content=body.content,
        attached=attached,
        provider=provider,
        model=model,
        library=library,
        workspace=workspace,
        tools=tools,
    )
    return StreamingResponse(turn, media_type=NDJSON, headers=STREAM_HEADERS)


async def begin_turn(
    app: Any,
    *,
    store: Any,
    settings_store: Mnemosyne,
    conversation: dict[str, Any],
    content: str,
    attached: list[dict[str, Any]],
    provider: Provider,
    model: str,
    library: Any,
    workspace: Any,
    tools: list[Any],
    approval_timeout_s: float | None = None,
    plans: Any = None,
    num_ctx: int | None = None,
    company: Any = None,
    background: bool = False,
    select_tools: bool = True,
) -> AsyncIterator[str]:
    """Store the user's message and start the reply (agent loop, NDJSON events). Shared by chats,
    incognito chats and plan steps, so every turn gets the same memories, knowledge, tools,
    approvals and audit. ``background``: work nobody is watching, which lets chats go first;
    ``select_tools`` False describes every permitted tool instead of those the chat calls for."""
    settings = load_settings(settings_store)
    conversation_id = conversation["id"]
    user_message = store.add_message(conversation_id, "user", content, attachments=attached or None)
    if conversation["message_count"] == 0 and conversation["title"] == DEFAULT_TITLE:
        store.rename_conversation(conversation_id, _title_from(content or ", ".join(a["name"] for a in attached)))
    store.touch_conversation(conversation_id, provider.id, model)
    assistant = store.add_message(
        conversation_id, "assistant", "", status="streaming", provider=provider.id, model=model
    )
    runtime = ToolRuntime(
        tools=tools,
        permissions=load_permissions(settings_store),
        broker=app.state.broker,
        workspace=workspace,
        library=library,
        images=app.state.images,
        knowledge=getattr(app.state, "knowledge", None),
        plans=plans if plans is not None else getattr(app.state, "plans", None),
        conversation_id=conversation_id,
        approval_timeout_s=approval_timeout_s,
        prospects=getattr(app.state, "prospects", None),
        company=company if company is not None else getattr(app.state, "company", None),
    )
    start = {
        "type": "start",
        "provider": provider.id,
        "model": model,
        "conversation": store.get_conversation(conversation_id),
        "user_message": user_message,
        "assistant_message": assistant,
        "tools": [tool.name for tool in runtime.offered],
    }
    areas = areas_for(store.get_messages(conversation_id))
    if select_tools:
        runtime.areas = set(areas)
    # Without anything to work out, reasoning first only delays the answer (see selection.simple).
    quick = settings.reasoning == "never" or (
        settings.reasoning == "auto" and not background and not attached and simple(content)
    )
    # Departments ask for a larger context: their prompts carry briefs and design notes.
    options = GenerationOptions(
        temperature=settings.temperature,
        num_ctx=max(num_ctx, settings.num_ctx or 0) if num_ctx else settings.num_ctx,
        think=False if quick else None,
    )

    async def prepare() -> Prepared:
        """What The Logos knows: approved memories, and passages clearly related to this message."""
        system_prompt, aside = settings.system_prompt, ""
        if runtime.knowledge is not None:
            passages = [] if small_talk(content) or names_a_place(content) else await runtime.knowledge.relevant(content)
            runtime.citations.extend(citation(p, i) for i, p in enumerate(passages, start=1))
            system_prompt = "\n\n".join(part for part in (system_prompt.strip(), runtime.knowledge.memory_prompt()) if part)
            aside = passages_prompt(passages)
            if passages and runtime.areas is not None and areas == {"knowledge"}:
                runtime.areas.clear()  # the search has been done; more_tools still offers another one
        return Prepared(
            system_prompt, aside, vision="vision" in await _capabilities(provider, model), ctx=await resolve_ctx(provider, model, options)
        )

    config = app.state.config
    return run_turn(
        store=store,
        provider=provider,
        model=model,
        options=options,
        conversation_id=conversation_id,
        assistant=assistant,
        start_event=start,
        system_prompt=settings.system_prompt,
        max_messages=settings.context_max_messages,
        runtime=runtime,
        # A department's or plan's long reasoning is its work; in a chat somebody is waiting for the answer.
        limits=AgentLimits(
            max_steps=config.max_steps, max_seconds=config.max_reply_s, **({"max_thinking_chars": None} if background else {})
        ),
        prepare=prepare,
        turns=app.state.turns,
        background=background,
    )


@router.post("/chat")
async def chat(
    body: ChatRequest,
    store: Mnemosyne = Depends(get_store),
    registry: ProviderRegistry = Depends(get_registry),
) -> StreamingResponse:
    """Stateless streaming chat; nothing is persisted."""
    settings = load_settings(store)
    provider, model = await resolve_model(registry, settings, body.provider, body.model)
    context = [
        ChatMessage(
            m.role,
            m.content,
            tool_calls=tuple(
                ToolCall(c.id or new_tool_call_id(), c.function.name, c.function.arguments) for c in m.tool_calls
            ),
            tool_name=m.tool_name,
            tool_call_id=m.tool_call_id,
        )
        for m in body.messages
    ]
    tools = (
        [ToolSpec(t.function.name, t.function.description, t.function.parameters) for t in body.tools]
        if body.tools
        else None
    )
    options = GenerationOptions(temperature=settings.temperature, num_ctx=settings.num_ctx)
    start = {"type": "start", "provider": provider.id, "model": model}
    return StreamingResponse(
        stream_reply(provider, model, context, options, start, tools=tools),
        media_type=NDJSON,
        headers=STREAM_HEADERS,
    )
