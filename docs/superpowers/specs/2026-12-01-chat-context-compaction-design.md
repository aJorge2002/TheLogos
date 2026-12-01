# Chat context compaction — design

Date: 2026-12-01 · Status: draft for approval

## Why

The Logos generates on the laptop's integrated Arc 140V, which also draws the screen. A large
context (`logos-engineer` currently runs at 32K) reserves several GB of shared graphics memory and
makes every model call re-read a long prompt, so the whole computer turns sluggish while it writes.
The owner wants chats and agent tasks to run at **16K** (down from 32K) without the agent losing
the thread of what it is doing.

## How it works today

- `build_context` (`backend/nous/context.py`) sends the system prompt (with memories and Library
  passages added in `begin_turn`, `backend/api/chat.py`) plus the **last `context_max_messages`
  (default 20) usable messages**. Older messages are dropped with no trace.
- The window is counted in **messages, not size**. One tool result may be up to
  `MAX_RESULT_CHARS = 24_000` characters (~6K tokens) (`backend/praxis/agent.py`).
- `run_turn` rebuilds the context before **each of up to `MAX_STEPS = 8` model calls** in one turn.
- When the prompt exceeds `num_ctx`, Ollama silently cuts the front — which can include the system
  prompt and memories.
- `num_ctx` setting is optional (`None` → the model's own default; `logos-engineer` sets 32768).

## Goals

1. Every prompt The Logos sends fits the context it will actually run at, measured by size.
2. Long chats and multi-step agent turns keep the task: what was asked, what was done, what was
   found, what is next.
3. Little extra graphics work: no model call unless a chat really is too big.
4. The owner can see when and what was condensed.

## Non-goals

- Changing the default `num_ctx` or the model (the owner can set 16K in Settings; this makes that safe).
- Moving work to a new chat. Compaction happens **inside the same chat** (decided).
- Summarising for the owner's reading (the full history stays visible and unchanged).
- Compacting the stateless `/api/chat` endpoint (the client owns that context).

## Anti-goals (failure even if it "works")

- A summary call on every reply (that adds graphics load — the opposite of the point).
- Silently losing the system prompt, memories, the current request, or a tool call's result in the
  middle of an exchange.
- A failed summary breaking the turn.
- Deleting or rewriting stored messages. Compaction only changes what is *sent*.
- Sending any data anywhere new: the summary uses the chat's own provider and model.

## Approaches considered

- **A. Trim first, summarise only when needed — chosen.** Size-aware budget; shrink old tool results
  without a model call; if still over, one summary call folds older messages into a stored summary.
  Lowest graphics cost that still keeps the thread.
- B. Trim only. Same budget and tool-result shrinking, then drop oldest by size. No extra model work,
  but dropped messages are forgotten — today's problem, just measured better.
- C. Running summary every turn. Always ready, but a model call per reply — works against the goal.

The owner chose to continue in the **same chat** over a linked new chat (keeps plans, approvals,
workspace and incognito chats — all keyed by conversation — working unchanged), and left the
approach to my recommendation (A).

## Design

### 1. Budget

- **Effective context** `ctx`: `settings.num_ctx` if set (or the larger departmental value already
  computed in `begin_turn`); otherwise the model's `num_ctx` parameter from Ollama `/api/show`
  (cached per model, like `capabilities`); otherwise 4096. OpenAI-compatible providers: setting or 8192.
- **Prompt budget** = `ctx` − room for the reply (`min(ctx // 4, 2048)` tokens) − tool-spec size.
- **Token estimate**: characters ÷ 3.5 (deliberately pessimistic; English averages ~4), images a
  fixed 768 each. Pure function, unit-tested. *(Builder may calibrate against Ollama's
  `prompt_eval_count`, but must not depend on it — cached prefixes make it unreliable.)*
- **Trigger** at 75% of the prompt budget; **target** after compaction ≤ 50%, so it does not
  re-trigger on the next step.
- **Fixed costs are large.** The 20 default tool specs measure ~14,900 characters (~4,300 tokens).
  At 8K that leaves ~1,900 tokens of prompt budget — not enough for a system prompt, memories,
  passages and a summary. See *Open question* at the end. *(My call:)* if the prompt budget comes
  out below 1,024 tokens, compaction still runs to its target but The Logos emits a one-time
  `notice` per chat: "Context size N is too small for the tools and memories; raise it in
  Settings." It never sends a prompt it knows is over `ctx` without that notice.

### 2. Always kept whole

The system prompt (with memories and passages), the stored summary, the **latest user message**, and
every message after it in the current turn (the live tool exchange). If these alone exceed the
budget, the oldest tool results *within the current turn* other than the newest are shrunk (step 3);
the latest user message is never cut. *(My call:)* if the latest user message alone exceeds the
prompt budget, the turn ends with an `error` event before any model call: "This message is too
long for the current context size (N tokens). Attach it as a file instead, or raise the context
size." — rather than letting Ollama silently cut the front.

The fold boundary must respect the existing rules in `context.py`: a window never opens on a
`tool` message, and calls without results are dropped (`_answered_calls_only`).

### 3. Stage 1 — shrink old tool results (no model call)

Tool results older than the newest one are replaced **in the outgoing context only** by an excerpt:
first 1,200 characters + `[… N characters shortened for the model]`. The newest tool result is sent
as stored (results are already clipped to `MAX_RESULT_CHARS` when saved, by `_clip` in
`praxis/agent.py`). If the context now fits under the trigger, stop.

### 4. Stage 2 — summarise (one model call)

- Choose the oldest messages to fold so the remainder fits the 50% target, never splitting a tool
  call from its result (extend the cut to the end of that exchange).
- Call the same provider/model, **no tools**, temperature 0.2, **the same `num_ctx` as the chat**
  (a different value makes Ollama reload the model), thinking off, with: the previous summary (if
  any) + the messages being folded (tool results at stage-1 size). If that input is itself over
  half of `ctx`, fold in chunks (summary of chunk 1 → input to chunk 2).
- Thinking off needs a new `GenerationOptions.think: bool | None` (default `None` = unchanged);
  the Ollama provider sends `"think": false` when set; the OpenAI-compatible provider ignores it.
- Instructions ask for ≤ ~400 words under fixed headings: **Goal** (quote the owner's original
  request verbatim, up to 500 characters), **Done so far**, **Facts & decisions** (names, numbers,
  file paths, library ids), **Open / next**. It must not invent; it must keep anything the owner
  asked to remember.
- Store it (§6) and use it in the context as a system message placed after the main system prompt:
  `Summary of earlier conversation (messages before this point are not shown to you): …`
- `context_max_messages` stays as an upper cap on the window. *(My call:)* going over it is also a
  trigger, but batched: a summary is written once **at least 10** messages are outside the window
  and not yet summarised, so a long chat of short messages is folded every ~10 messages rather than
  forgotten, without a summary call per reply. Until a batch is reached, the few beyond the cap are
  left out as today.

### 5. Failure

If the summary call errors, goes **90 s with no output**, runs over **4 minutes in total** (the
Arc 140V is slow on long inputs; chunking keeps each call bounded), or returns empty: fall back to dropping the oldest
messages by size (approach B), emit a `notice` ("Could not condense earlier messages; the oldest were
left out"), log it, and carry on. The turn never fails because of compaction. Cancelling the turn
cancels the summary call.

### 6. Storage — schema v10

New table (no change to `messages`, whose role `CHECK` would need a table rebuild):

```sql
CREATE TABLE context_summaries (
    id               INTEGER PRIMARY KEY AUTOINCREMENT,
    conversation_id  INTEGER NOT NULL REFERENCES conversations(id) ON DELETE CASCADE,
    through_message_id INTEGER NOT NULL,   -- every message with id <= this is covered
    content          TEXT NOT NULL,
    provider         TEXT, model TEXT,
    folded_count     INTEGER NOT NULL,
    created_at       TEXT NOT NULL
);
CREATE INDEX idx_context_summaries_conv ON context_summaries(conversation_id, id);
```

Latest row per conversation is the active summary; earlier rows are kept as history (cheap, and
shows the chain). Bound parameters throughout. Incognito chats use their own throwaway database, so
their summaries vanish with them.

### 7. Where it lives

- `backend/nous/context.py`: token estimate, budget, stage-1 shrinking, choosing what to fold,
  `build_context(..., summary=..., budget=...)` — pure and unit-tested.
- `backend/nous/compaction.py` (new): the summary prompt and the summarising call (provider-agnostic).
- `backend/praxis/agent.py` `run_turn`: before each model call, build → if over trigger, compact
  (emit events, store summary) → rebuild → call.
- `backend/nous/ollama.py`: read `num_ctx` from `/api/show` alongside capabilities.
- `backend/mnemosyne/store.py`: migration v10, `add_summary`, `latest_summary`, `list_summaries`.

### 8. Events and interface

- New NDJSON event `{"type": "compacted", "summary": {id, through_message_id, folded_count, content}}`
  sent after a summary is stored; a `notice` "Condensing earlier messages…" precedes the call so the
  pause is explained. Mirror in `frontend/src/api/types.ts`; update the event list in `AGENTS.md`.
- Conversation detail responses include `summaries` (Pydantic model in `backend/schemas.py`).
- `ChatView` draws a slim divider after the message `through_message_id`:
  `── Earlier messages condensed for the model · show summary ──`; clicking expands the summary text.
  Messages above it stay fully visible and searchable.

## Tests (pytest, fake provider, temp data dir)

- Estimate and budget arithmetic; `ctx` resolution order.
- Stage 1 alone brings an over-budget agent turn under budget; newest result untouched.
- Never splits a tool call from its result; latest user message always whole.
- Stage 2 stores a summary, uses it on the next call, does not re-trigger immediately.
- Chained summaries (second summary includes the first).
- Summary call failure → fallback + notice, turn completes.
- Migration v10 from a v9 database; cascade delete with the conversation.
- `/api/show` `num_ctx` parsing; fallback when absent.

### 9. Scope across callers

`begin_turn` is shared by chats, incognito chats, plan steps (`praxis/planner.py`) and department
workers (`agora/company.py`). *(My call:)* compaction applies to all of them — plan steps are
exactly the long agent tasks this is for. The summary runs before a model call, never while a tool
waits for approval, so approval timeouts are unaffected. Department stream readers already ignore
unknown events, so `compacted` is harmless to them.

## Target size (owner's decision)

Tool specs alone take ~4,300 tokens, so 8K leaves too little room. The owner chose **16K** as the
working size for this design. Slimming the tools sent per turn (to make 8K workable) is a possible
later, separate project and is out of scope here.

## Left to the builder

Exact wording of the summary prompt and divider, excerpt sizes within ±50%, whether to calibrate the
estimate from `prompt_eval_count`, and component structure in the frontend.
