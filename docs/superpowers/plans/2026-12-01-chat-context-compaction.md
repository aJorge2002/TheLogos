# Chat Context Compaction Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Every prompt The Logos sends fits the context size it runs at (16K target), and long chats and agent turns keep their thread by shrinking old tool results and, when still too big, folding older messages into a stored summary inside the same chat.

**Architecture:** Pure, size-aware context building in `backend/nous/context.py` (estimate → shrink old tool results → choose what to fold → drop oldest as last resort). A new `backend/nous/compaction.py` makes the one summarising call. `run_turn` checks before every model call, compacts when needed, stores the summary (schema v10 table `context_summaries`), and emits `notice`/`compacted` events. The chat view draws a divider where earlier messages were condensed.

**Tech Stack:** Python 3.12, FastAPI, SQLite, anyio, httpx, pytest · React + TypeScript, vitest.

**Spec:** `docs/superpowers/specs/2026-12-01-chat-context-compaction-design.md` (read it first; this plan argues from it).

## Global Constraints

- Every SQL statement uses bound parameters. Migrations bump `PRAGMA user_version` inside a transaction (pattern: `_MIGRATE_V9` in `backend/mnemosyne/store.py`).
- Stored messages are never deleted or rewritten by compaction; only what is *sent* changes.
- The summary uses the chat's own provider, model and **same `num_ctx`**; no new data flow.
- Token estimate: characters ÷ 3.5 (round up); each image 768 tokens.
- Reply reserve: `min(ctx // 4, 2048)` tokens. Trigger: 75% of prompt budget. Target: ≤ 50%.
- Low-budget threshold: prompt budget < 1,024 tokens.
- Stage-1 excerpt: first 1,200 characters + `\n[… N characters shortened for the model]`.
- Count-trigger batch: ≥ 10 messages outside `context_max_messages` and not yet summarised.
- Summary call: no tools, temperature 0.2, `think=False`, idle timeout 90 s, total 240 s.
- `ctx` fallback: Ollama 4096 when neither setting nor model parameter exists; OpenAI-compatible 8192.
- Fixed copy:
  - notice before summary: `Condensing earlier messages…`
  - fallback notice: `Could not condense earlier messages; the oldest were left out.`
  - low-budget notice: `Context size {ctx} is too small for the tools and memories; raise it in Settings.`
  - oversized message error: `This message is too long for the current context size ({ctx} tokens). Attach it as a file instead, or raise the context size.`
  - summary system message prefix: `Summary of earlier conversation (messages before this point are not shown to you):`
  - divider: `Earlier messages condensed for the model` · button `Show summary` / `Hide summary`
- Run tests with `uv run python -m pytest` (never `pytest.exe`); full suite `.\test.ps1`.
- Tests never touch the real database or Ollama (`backend/tests/conftest.py` `FakeProvider`, temp data dir).

## Review Focus

1. **A chat whose latest turn is one giant tool exchange** (8 tool steps, each a 24,000-char result) — the newest result is sent whole, older ones in that turn shrink, and the prompt fits; it must never drop the latest user message or orphan a tool result. → test in Task 2 (`test_current_turn_tool_results_shrink_but_newest_whole`).
2. **A second compaction in the same chat** — the new summary must carry the old one forward, and messages already covered are never folded twice. → Task 2 (`test_plan_fold_starts_after_existing_summary`) and Task 6 (`test_second_compaction_chains_previous_summary`).
3. **The owner cancels while "Condensing…" shows** — the summary call is cancelled, no summary row is written, the reply is marked cancelled/interrupted as today. → Task 6 (`test_cancel_during_summary_stores_nothing`).
4. **An incognito chat compacts** — the summary lives in the throwaway database and is gone with it; nothing lands in `data/logos.db`. → Task 3 (`test_incognito_summary_stays_in_throwaway_store`).
5. **Model without a `num_ctx` parameter and no setting** — falls back to 4096, the low-budget notice is emitted once per turn, and the turn still completes. → Task 6 (`test_low_budget_notice_once_per_turn`).

---

### Task 1: Size estimates and the prompt budget

**Files:**
- Modify: `backend/nous/context.py`
- Test: `backend/tests/test_context_budget.py` (new)

**Interfaces:**
- Produces:
  - `estimate_text(text: str) -> int` — `ceil(len(text) / 3.5)`.
  - `estimate_messages(messages: list[ChatMessage]) -> int` — per message: `estimate_text(content)` + for each tool call `estimate_text(name) + estimate_text(json.dumps(arguments))` + 768 per image + 4 overhead.
  - `estimate_tools(specs: list[ToolSpec] | None) -> int` — `estimate_text(json.dumps([s.as_dict() for s in specs]))`, 0 for None.
  - `prompt_budget(ctx: int, specs: list[ToolSpec] | None) -> int` — `ctx - min(ctx // 4, 2048) - estimate_tools(specs)` (may be ≤ 0).
  - Constants: `CHARS_PER_TOKEN = 3.5`, `IMAGE_TOKENS = 768`, `TRIGGER = 0.75`, `TARGET = 0.5`, `LOW_BUDGET = 1024`.

- [ ] **Step 1: Write failing tests**

```python
def test_estimate_text_rounds_up():
    assert estimate_text("") == 0
    assert estimate_text("abcd") == 2          # 4 / 3.5 → 1.14 → 2
    assert estimate_text("x" * 35) == 10

def test_estimate_messages_counts_images_and_calls():
    msgs = [ChatMessage("user", "x" * 35, images=("b64",)),
            ChatMessage("assistant", "", tool_calls=(ToolCall("c1", "read_file", {"path": "a.md"}),))]
    assert estimate_messages(msgs) == 10 + 768 + 4 + estimate_text(json.dumps({"path": "a.md"})) + estimate_text("read_file") + 4

def test_prompt_budget_reserves_reply_and_tools():
    assert prompt_budget(16384, None) == 16384 - 2048
    assert prompt_budget(4096, None) == 4096 - 1024
    specs = [ToolSpec("t", "d" * 350, {})]
    assert prompt_budget(16384, specs) == 16384 - 2048 - estimate_tools(specs)
```

- [ ] **Step 2: Run** `uv run python -m pytest backend/tests/test_context_budget.py -q` — expected FAIL (ImportError).
- [ ] **Step 3: Implement** the functions and constants above in `backend/nous/context.py`; export them from `backend/nous/__init__.py`.
- [ ] **Step 4: Run** the same command — expected PASS.
- [ ] **Step 5: Commit** `git commit -m "Context: size estimates and prompt budget"`

---

### Task 2: Size-aware context building and fold selection

**Files:**
- Modify: `backend/nous/context.py`
- Test: `backend/tests/test_context_budget.py`, existing `backend/tests/test_providers.py` (must still pass unchanged)

**Interfaces:**
- Consumes: Task 1 functions.
- Produces:
  - `build_context(history, *, system_prompt: str, max_messages: int, summary: dict | None = None, budget: int | None = None) -> list[ChatMessage]`
    - `summary` is a `context_summaries` row (`through_message_id`, `content`). Messages with `id <= through_message_id` are excluded; the summary is sent as a second `system` message: prefix (Global Constraints) + `"\n\n"` + content, directly after the main system prompt.
    - With `budget=None` behaviour is exactly today's (existing tests pin it).
    - With `budget`: (1) stage-1 shrink every tool result except the newest; (2) if still over `budget`, drop the oldest messages *before the latest user message* (whole tool exchanges, never leaving a leading `tool` message) until it fits or none remain. The latest user message and everything after it are never dropped.
  - `shrink_tool_result(content: str) -> str` — excerpt rule from Global Constraints; content ≤ 1,200 chars returned unchanged.
  - `@dataclass(frozen=True) class FoldPlan: fold: list[dict]; reason: Literal["size", "count"]`
  - `plan_fold(history, *, system_prompt: str, max_messages: int, summary: dict | None, budget: int) -> FoldPlan | None`
    - Candidates: usable messages after the summary, before the latest user message.
    - Needed when the stage-1 context estimate > `TRIGGER * budget` (reason `size`), or ≥ 10 candidates fall outside the last `max_messages` (reason `count`).
    - Fold the shortest prefix of candidates so the remainder is ≤ `TARGET * budget` **and** ≤ `max_messages` messages; extend the boundary forward past any tool results belonging to the last folded call. Return `None` if not needed or nothing can be folded.

- [ ] **Step 1: Write failing tests** (helper `msg(id, role, content, **kw)` builds history dicts)

```python
def test_budget_none_keeps_todays_window(): ...            # same output as build_context(... ) without budget
def test_summary_replaces_covered_messages():
    ctx = build_context(hist, system_prompt="S", max_messages=20, summary={"through_message_id": 4, "content": "G"})
    assert [m.role for m in ctx[:2]] == ["system", "system"]
    assert ctx[1].content.startswith("Summary of earlier conversation") and ctx[1].content.endswith("G")
    assert all("m1" not in m.content for m in ctx)   # ids ≤ 4 gone
def test_old_tool_results_shrink_newest_whole():
    # two 24,000-char results; budget large enough after shrinking
    ctx = build_context(hist, system_prompt="", max_messages=20, budget=8000)
    tools = [m for m in ctx if m.role == "tool"]
    assert "shortened for the model" in tools[0].content and len(tools[1].content) == 24_000
def test_current_turn_tool_results_shrink_but_newest_whole(): ...   # Review Focus 1: 8 results after latest user msg
def test_over_budget_drops_oldest_whole_exchanges_never_latest_user(): ...
def test_plan_fold_none_when_small(): assert plan_fold(small, ..., budget=10_000) is None
def test_plan_fold_by_size_reaches_target():
    plan = plan_fold(big, system_prompt="", max_messages=200, summary=None, budget=4000)
    assert plan.reason == "size"
    rest = [m for m in big if m["id"] > plan.fold[-1]["id"]]
    assert estimate_messages(build_context(rest, system_prompt="", max_messages=200, budget=4000)) <= 2000
def test_plan_fold_by_count_needs_ten_outside_window():
    assert plan_fold(hist_of(29, short=True), ..., max_messages=20, budget=100_000) is None   # 9 outside
    assert plan_fold(hist_of(31, short=True), ..., max_messages=20, budget=100_000).reason == "count"
def test_plan_fold_never_splits_call_from_result(): ...   # last folded call's results are folded too
def test_plan_fold_starts_after_existing_summary(): ...   # Review Focus 2: no folded id ≤ through_message_id
```

- [ ] **Step 2: Run** `uv run python -m pytest backend/tests/test_context_budget.py backend/tests/test_providers.py -q` — new tests FAIL, old PASS.
- [ ] **Step 3: Implement** `shrink_tool_result`, `FoldPlan`, `plan_fold`, extended `build_context` in `backend/nous/context.py`. Keep `_usable` and `_answered_calls_only` applied first.
- [ ] **Step 4: Run** — all PASS.
- [ ] **Step 5: Commit** `git commit -m "Context: size-aware window, tool-result shrinking, fold selection"`

---

### Task 3: Storage — schema v10 and summaries in the API

**Files:**
- Modify: `backend/mnemosyne/store.py` (`SCHEMA_VERSION = 10`, `_MIGRATE_V10`, migration step, methods), `backend/schemas.py`, `backend/api/conversations.py:38-41`, `backend/api/incognito.py` (if it has its own detail route)
- Test: `backend/tests/test_mnemosyne.py`, `backend/tests/test_api_conversations.py` (or existing equivalent), `backend/tests/test_incognito*.py`

**Interfaces:**
- Produces:
  - Table exactly as in spec §6 (`context_summaries` + index).
  - `Mnemosyne.add_summary(conversation_id: int, *, through_message_id: int, content: str, folded_count: int, provider: str | None, model: str | None) -> dict`
  - `Mnemosyne.latest_summary(conversation_id: int) -> dict | None` (highest `id`)
  - `Mnemosyne.list_summaries(conversation_id: int) -> list[dict]` (ascending `id`)
  - `schemas.SummaryOut(id, conversation_id, through_message_id, content, folded_count, provider, model, created_at)`; `ConversationDetail.summaries: list[SummaryOut] = []`.

- [ ] **Step 1: Write failing tests**

```python
def test_summaries_roundtrip_and_latest(store): ...      # two rows; latest_summary returns the second
def test_summaries_cascade_with_conversation(store): ... # delete conversation → list_summaries == []
def test_migration_v9_to_v10(tmp_path): ...              # build a v9 db (existing helper pattern in test_mnemosyne), open → user_version 10, table exists
def test_conversation_detail_includes_summaries(client, app): ...  # GET /api/conversations/{id} → body["summaries"][0]["through_message_id"]
def test_incognito_summary_stays_in_throwaway_store(...): ...      # Review Focus 4: add via incognito store; real store has no rows
```

- [ ] **Step 2: Run** `uv run python -m pytest backend/tests/test_mnemosyne.py -q -k summar` — FAIL.
- [ ] **Step 3: Implement** migration, methods (bound parameters), schema, and add `"summaries": store.list_summaries(id)` to the conversation (and incognito) detail responses.
- [ ] **Step 4: Run** the backend suite `uv run python -m pytest -q` — PASS.
- [ ] **Step 5: Commit** `git commit -m "Mnemosyne v10: context summaries"`

---

### Task 4: Provider support — thinking off and the model's context size

**Files:**
- Modify: `backend/nous/base.py`, `backend/nous/ollama.py`, `backend/nous/openai_compat.py` (no-op), `backend/tests/conftest.py` (`FakeProvider.context_length`)
- Test: `backend/tests/test_providers.py`

**Interfaces:**
- Produces:
  - `GenerationOptions.think: bool | None = None`. Ollama `stream_chat` puts `payload["think"] = options.think` when not `None` (top-level field, not in `options`). OpenAI-compatible ignores it.
  - `OllamaProvider.context_length(model: str) -> int | None` — from the same cached `/api/show` response as `capabilities` (refactor to cache the whole show body per model): parse `parameters` text for a line `num_ctx <int>`; return `None` if absent or on error (not cached on error, like capabilities).
  - `class ContextTooSmall(ProviderError): status_code = 413; code = "context_too_small"` in `base.py`, exported.
  - `FakeProvider.context_length(self, model)` returns `self.ctx` (default `None`).

- [ ] **Step 1: Write failing tests**

```python
def test_ollama_sends_think_false(): ...       # MockTransport captures payload; GenerationOptions(think=False) → payload["think"] is False; default → "think" not in payload
def test_ollama_context_length_from_parameters():  # /api/show → {"parameters": "num_ctx 32768\ntemperature 0.6", "capabilities": ["tools"]}
    assert await provider.context_length("m") == 32768
    assert await provider.capabilities("m") == {"tools"}   # one /api/show request total
def test_ollama_context_length_absent_is_none(): ...
```

- [ ] **Step 2: Run** `uv run python -m pytest backend/tests/test_providers.py -q` — new FAIL.
- [ ] **Step 3: Implement** as above.
- [ ] **Step 4: Run** — PASS.
- [ ] **Step 5: Commit** `git commit -m "Nous: think option, model context length, ContextTooSmall"`

---

### Task 5: The summarising call

**Files:**
- Create: `backend/nous/compaction.py`
- Test: `backend/tests/test_compaction.py`

**Interfaces:**
- Consumes: `estimate_messages`, `shrink_tool_result` (Tasks 1–2), `GenerationOptions.think` (Task 4).
- Produces:
  - `IDLE_TIMEOUT_S = 90.0`, `TOTAL_TIMEOUT_S = 240.0`, `SUMMARY_PROMPT: str`
  - `async def summarise(provider: Provider, model: str, *, ctx: int, previous: str | None, messages: list[dict]) -> str`
    - Sends `[system: SUMMARY_PROMPT, user: transcript]` with `GenerationOptions(temperature=0.2, num_ctx=ctx, think=False)`, `tools=None`; collects `content` events only.
    - Transcript: previous summary (if any) under `Previous summary:`, then each message as `Owner:` / `The Logos:` / `Tool <name> result:` lines, tool results passed through `shrink_tool_result`, tool calls as `[called <name> <json args>]`.
    - Chunking: if the transcript estimate exceeds `ctx // 2`, split messages into consecutive chunks each under it; summarise chunk 1, feed its result as `previous` for chunk 2, and so on.
    - Raises `CompactionFailed(reason: str)` on provider error, empty result, no event for `IDLE_TIMEOUT_S`, or total time over `TOTAL_TIMEOUT_S` (`anyio.fail_after` around the whole; per-event `anyio.fail_after(IDLE_TIMEOUT_S)` around each `__anext__`). Cancellation propagates (not converted).
  - `SUMMARY_PROMPT` asks for ≤ ~400 words under headings **Goal** (owner's original request verbatim, up to 500 characters), **Done so far**, **Facts & decisions** (names, numbers, file paths, library ids), **Open / next**; never invent; keep anything the owner asked to remember. Exact wording is the builder's.

- [ ] **Step 1: Write failing tests** (FakeProvider with `script`)

```python
async def test_summarise_returns_text_and_uses_settings(provider):
    provider.script = [{"chunks": ["Goal: x"]}]
    out = await summarise(provider, "m", ctx=16384, previous=None, messages=hist)
    call = provider.calls[0]
    assert out == "Goal: x" and call["tools"] is None
    assert call["options"] == GenerationOptions(temperature=0.2, num_ctx=16384, think=False)
async def test_previous_summary_is_in_transcript(provider): ...
async def test_long_input_is_chunked(provider): ...   # 2 calls; 2nd call's transcript contains 1st result
async def test_empty_result_raises(provider): ...
async def test_provider_error_raises_compaction_failed(provider): ...
async def test_idle_timeout_raises(monkeypatch, provider): ...   # IDLE_TIMEOUT_S=0.05; provider sleeps 0.2 before first chunk
```

- [ ] **Step 2: Run** `uv run python -m pytest backend/tests/test_compaction.py -q` — FAIL.
- [ ] **Step 3: Implement** `backend/nous/compaction.py`.
- [ ] **Step 4: Run** — PASS.
- [ ] **Step 5: Commit** `git commit -m "Nous: summarising call for context compaction"`

---

### Task 6: Wire it into the agent turn

**Files:**
- Modify: `backend/praxis/agent.py` (`run_turn`), `backend/api/chat.py` (`begin_turn`, `_capabilities` neighbour)
- Test: `backend/tests/test_agent_compaction.py` (new; reuse the `collect_turn` pattern from `test_agent.py:193`)

**Interfaces:**
- Consumes: everything above.
- Produces:
  - `run_turn(..., ctx: int | None = None)` — new keyword; `None` keeps today's behaviour exactly (existing tests unchanged).
  - `async def resolve_ctx(provider, model, options: GenerationOptions) -> int` in `backend/api/chat.py`: `options.num_ctx` → `await provider.context_length(model)` if the provider has it → `4096` for `kind == "ollama"`, else `8192`. `begin_turn` passes `ctx=await resolve_ctx(...)` and, when `options.num_ctx` is `None`, leaves options unchanged (Ollama keeps using the model's own value).
- Behaviour in `run_turn` when `ctx` is set, before each model call:
  1. `budget = prompt_budget(ctx, specs)`. If `budget < LOW_BUDGET` and not yet sent this turn → `notice` (low-budget copy).
  2. If the latest user message alone (estimate) exceeds `budget` → raise `ContextTooSmall(<oversized copy>)` (existing handler saves `status="error"` and emits `error` with `code="context_too_small"`, `status=413`). Check once, before the first call.
  3. `summary = store.latest_summary(cid)`; `plan = plan_fold(history, ..., summary=summary, budget=budget)`.
  4. If `plan`: emit `notice` `Condensing earlier messages…`; `text = await summarise(provider, model, ctx=ctx, previous=summary and summary["content"], messages=plan.fold)`; on success `row = store.add_summary(cid, through_message_id=plan.fold[-1]["id"], content=text, folded_count=len(plan.fold), provider=provider.id, model=model)` and emit `{"type": "compacted", "summary": row}`; on `CompactionFailed` emit fallback `notice` and log.
  5. `context = build_context(..., summary=store.latest_summary(cid), budget=budget)` and call the model.

- [ ] **Step 1: Write failing tests**

```python
async def test_small_chat_no_compaction(): ...                # ctx=16384; no notice/compacted; one model call
async def test_size_trigger_compacts_then_answers():
    # history with ~40,000 chars before the latest user message; ctx=8192, no tools
    # script: [{"chunks": ["SUMMARY"]}, {"chunks": ["Answer"]}]
    assert types(events) == ["start", "notice", "compacted", "delta", "done"]
    assert store.latest_summary(cid)["content"] == "SUMMARY"
    assert provider.calls[1]["messages"][1].content.endswith("SUMMARY")
async def test_no_retrigger_on_next_tool_step(): ...          # summary once, then 2 tool steps → 1 summary call total
async def test_second_compaction_chains_previous_summary(): ... # Review Focus 2: 2nd summarise call's transcript contains 1st summary
async def test_summary_failure_falls_back_and_completes(): ... # script[0] error → notice fallback copy, then "done"; no summary row; prompt fits budget
async def test_oversized_user_message_errors_before_model_call():
    assert events[-1]["code"] == "context_too_small" and provider.calls == []
async def test_low_budget_notice_once_per_turn(): ...         # Review Focus 5: ctx=4096 + default tools, 2 steps → exactly one low-budget notice
async def test_cancel_during_summary_stores_nothing(): ...     # Review Focus 3: cancel scope around the turn while summarise awaits; no summary row
def test_begin_turn_resolves_ctx_from_model(client, provider): ... # provider.ctx=16384; chat via API; run_turn received ctx 16384 (assert via compaction not triggering at 10K chars, or monkeypatch)
```

- [ ] **Step 2: Run** `uv run python -m pytest backend/tests/test_agent_compaction.py -q` — FAIL.
- [ ] **Step 3: Implement** in `run_turn` and `begin_turn`.
- [ ] **Step 4: Run** the whole backend suite `uv run python -m pytest -q` — PASS (existing agent/plan/company tests unchanged).
- [ ] **Step 5: Commit** `git commit -m "Praxis: compact long contexts before each model call"`

---

### Task 7: Interface, docs

**Files:**
- Modify: `frontend/src/api/types.ts` (`Summary`, `ConversationDetail.summaries`, stream event `{ type: "compacted"; summary: Summary }`), `frontend/src/hooks/useChat.ts` (keep `summaries` state; append on `compacted`; load from conversation detail), `frontend/src/components/ChatView.tsx` (new prop `summaries?: Summary[]`; divider after the message whose id is each summary's `through_message_id` — or the last visible message with a lower id if that one is a hidden `tool` message), new `frontend/src/components/SummaryDivider.tsx`, `AGENTS.md` (event list adds `notice`, `compacted`), `docs/PROGRESS.md`, `docs/DECISIONS.md`
- Test: `frontend/src/components/compaction.test.tsx` (new)

**Interfaces:**
- Consumes: `SummaryOut` shape from Task 3, `compacted` event from Task 6.
- Produces: `SummaryDivider({ summary }: { summary: Summary })` — divider copy and Show/Hide toggle from Global Constraints; summary text shown as plain text (no HTML).

- [ ] **Step 1: Write failing tests**

```tsx
it("draws the divider after the covered message", () => { /* render ChatView with 4 messages, summaries [{through_message_id: 2}] → divider sits between message 2 and 3 */ });
it("divider after a hidden tool message attaches to the previous visible one", () => {});
it("toggles the summary text", async () => { /* click "Show summary" → text visible; "Hide summary" → hidden */ });
it("useChat appends a summary on a compacted event", () => { /* reuse stream.test.ts helpers */ });
```

- [ ] **Step 2: Run** `cd frontend; npx vitest run src/components/compaction.test.tsx` — FAIL.
- [ ] **Step 3: Implement** types, hook, `SummaryDivider`, `ChatView` prop.
- [ ] **Step 4: Run** `.\test.ps1` — all PASS (backend, typecheck, vitest).
- [ ] **Step 5: Update docs** — `AGENTS.md` event list; `docs/PROGRESS.md` milestone entry; `docs/DECISIONS.md` entry: "Context compaction in the same chat, trim-then-summarise, 16K target; tool-list slimming deferred."
- [ ] **Step 6: Commit** `git commit -m "Chat view: condensed-messages divider; docs"`

---

## Spec deviations to confirm

- The low-budget notice is sent **once per turn**, not once per chat (once-per-chat would need a stored flag; per turn keeps it stateless).
