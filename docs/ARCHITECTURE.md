# Architecture

The Logos is one local process: a FastAPI server that exposes a JSON/NDJSON API and serves the built
React interface. It talks to Ollama on the same machine, runs image models in its own process, and
keeps everything in one SQLite file and a few folders.

```mermaid
flowchart TB
    UI["React interface<br/>Chat, Web Studio, Business, Plans, Library"]
    subgraph P["One process, 127.0.0.1:8000"]
        API["api/<br/>HTTP and NDJSON streams"]
        AGENT["praxis/<br/>agent loop, policy, approvals, audit"]
        AGORA["agora/<br/>departments, work orders, Web Studio"]
        NOUS["nous/<br/>providers, context fitting, reply metrics"]
        MNEMO["mnemosyne/<br/>conversations, library, hybrid search"]
        POIESIS["poiesis/<br/>image engine (OpenVINO)"]
    end
    OLLAMA["Ollama<br/>chat and embedding models"]
    GPU[("Shared GPU memory")]
    DISK[("SQLite and files")]
    UI -->|"HTTP"| API
    API --> AGENT
    API --> AGORA
    AGORA -->|"each step is an agent turn"| AGENT
    AGORA -->|"photos"| POIESIS
    AGENT --> NOUS
    AGENT -->|"tools"| MNEMO
    AGENT -->|"tools"| POIESIS
    NOUS -->|"HTTP"| OLLAMA
    MNEMO --> DISK
    OLLAMA --> GPU
    POIESIS --> GPU
```

Two things share one integrated GPU: the chat model (through Ollama) and the image model (in this
process). Web Studio therefore unloads the chat model before it makes photos, only one image model is
ever loaded, and there is one generation at a time in the chat.

## Backend (`backend/`)

| Module | Responsibility |
|---|---|
| `app.py` | `create_app(config, registry)` factory: store, providers, middleware, routers, static UI |
| `main.py` | Entry point: loads `.env`, builds config, runs uvicorn |
| `config.py` | `AppConfig` from environment variables; local-only defaults |
| `schemas.py` | Pydantic request/response models and default settings |
| `errors.py` | Structured JSON errors `{detail, status[, code]}` |
| `services.py` | Settings loading, model resolution (which provider/model serves a request) |
| `mnemosyne/store.py` | Conversation, message and settings persistence |
| `mnemosyne/library.py` | The Library of Alexandria: streamed uploads, de-duplication, profiling |
| `api/library.py` | `/api/library` upload, list, detail, delete |
| `nous/base.py` | Provider protocol, data types, provider error hierarchy |
| `nous/ollama.py` | Ollama adapter (`/api/tags`, streaming `/api/chat`, `/api/ps` for models in memory, unloading) |
| `nous/openai_compat.py` | OpenAI-compatible adapter (`/models`, streaming `/chat/completions`) |
| `nous/context.py` · `compaction.py` | Fits every prompt to the context size; folds older messages into a stored summary |
| `nous/metrics.py` | `ReplyClock`: what a reply cost, from the provider's counters and a monotonic clock |
| `hardware.py` | Processor, graphics adapter and memory, read from the operating system |
| `nous/registry.py` | Configured providers; first one is the default |
| `api/system.py` | `/api/health`, `/api/status`, `/api/runtime`, `/api/models`, `/api/settings` |
| `api/conversations.py` | Conversation CRUD |
| `api/chat.py` | Streaming chat, persistence of replies, cancellation |
| `api/praxis.py` | `/api/tools`, `/api/permissions`, `/api/approvals`, `/api/audit` |
| `security.py` | `OriginGuard`: refuses state-changing requests from other websites |
| `praxis/tools.py` | `Tool` (name, schema, risk, runner), argument validation |
| `praxis/files.py` | `FileSandbox`: allowed folders, resolved paths, protected files |
| `praxis/builtin.py` | Built-in tools: `current_time`, `list_directory`, `read_file`, `write_file`, `run_python`, `run_command` |
| `praxis/execution.py` | Bounded execution for code tools (workspace, time limit, output cap, scrubbed environment) |
| `praxis/safeguards.py` | Detects destructive or risky calls that must ask even when a tool is allowed |
| `poiesis/engine.py` | `ImageEngine`: text-to-image, from reference, region edits; noise check; idle unload |
| `poiesis/tools.py` | `generate_image`, `compose_marketing` |
| `poiesis/brand.py` · `compose.py` | Brand kit; exact-text composition for eight platform formats |
| `api/brand.py` | `/api/brand`, `/api/brand/fonts` |
| `praxis/policy.py` | `Permissions` (stored in settings), allow/ask/deny decisions |
| `praxis/approvals.py` | `ApprovalBroker`: pending approvals, timeouts, withdrawal |
| `praxis/agent.py` | The agent loop for a conversation turn |
| `praxis/limits.py` · `ledger.py` | How much work one reply may take; finds repeats and standstill, writes the fallback summary |
| `praxis/selection.py` | Which tools a chat describes to the model, and whether a message needs reasoning |
| `nous/priority.py` | Chats go before background work on the graphics chip |
| `bench/` | Benchmarks of the chat pipeline on invented data (`python -m backend.bench`) |
| `praxis/planner.py` | Plans: propose, approve, run step by step (resumable), schedules |
| `agora/orders.py` · `company.py` | Work orders, one worker per department, handoffs, strict JSON with repairs |
| `agora/webstudio.py` | The website pipeline: phases, copy rules, staging, revisions |
| `agora/sitebuilder.py` · `sitecheck.py` | Content and theme to one HTML file; checks on the finished page |

### API

| Method & path | Purpose |
|---|---|
| `GET /api/health` | Backend liveness `{status, version}` |
| `GET /api/status` | Backend, providers (reachability, model count), storage, settings |
| `GET /api/models` | Models from all providers; `503` if no provider is reachable, `status: "partial"` if some are |
| `GET /api/settings` · `PATCH /api/settings` | Preferences |
| `POST /api/models/load` | Load the chat's model before the first message (does nothing if it is loaded or the memory is needed) |
| `GET /api/runtime` | Models in memory (size, GPU share, context), free memory, departments at work, what waits for the user |
| `GET /api/conversations` · `POST /api/conversations` | List chats (most recent first) / create |
| `GET /api/conversations/{id}` | Conversation with messages |
| `PATCH /api/conversations/{id}` | Rename |
| `DELETE /api/conversations/{id}` | Delete (cascades to messages) |
| `POST /api/conversations/{id}/messages` | Send a message, stream the reply (NDJSON) |
| `POST /api/chat` | Stateless streaming chat (nothing stored); accepts `tools` and tool-call history |
| `GET /api/tools` | Tools with risk, effective mode and whether they are offered |
| `GET /api/permissions` · `PATCH /api/permissions` | Tools on/off, allowed folders, per-tool modes |
| `GET /api/approvals` · `POST /api/approvals/{id}` | Pending approvals / approve or deny one |
| `GET /api/audit?limit&before_id` | Audit log, newest first |
| `POST /api/company/build` | A website brief: a name, and optionally trade, town, contacts, colours, voice, facts |
| `POST /api/company/sites/{id}/revise` · `…/rebuild` | Change what is asked / start again (`409` while one is under way) |
| `GET /api/company/sites/{id}/files` | The files written and the earlier versions kept |

Interactive documentation: <http://127.0.0.1:8000/docs>.

### Chat lifecycle

1. Validate the conversation, resolve provider and model (`400` unknown model, `503` provider
   unreachable) — **before** anything is stored or streamed.
2. Store the user message; auto-title the conversation from the first message.
3. Insert the assistant message with status `streaming` and send `start`; only then look up passages.
4. Build the context: system prompt and memories, the usable messages, and the passages with the latest
   request. Then stream `thinking`* / `delta`* → `done` | `error`.
5. On completion the message becomes `complete`; on a provider failure, `error` (partial text kept).
6. **Cancellation**: when the client disconnects (Stop button), Starlette cancels the response.
   The generator closes the upstream stream in a shielded scope — which makes Ollama stop
   generating — and stores the partial reply as `cancelled`.
7. On startup, any message still `streaming` (process killed mid-reply) becomes `interrupted`.

### The agent loop

- **It ends in an answer.** A reply may take `LOGOS_MAX_STEPS` steps and `LOGOS_MAX_REPLY_SECONDS` of working
  time (approvals do not count). It is ended early after two steps in a row with nothing new, or four that
  failed. The model then gets one call without tools; if that fails too, the reply is a summary of what was
  done and found, written from the record (`done` with `fallback: true`; a plan step then counts as failed).
- **Nothing is done twice for nothing.** An identical read is answered from the turn's own results until
  something changes; a call that was denied or cannot work is not repeated; a tool that broke three times is
  left alone. Each of these is in the audit log as `skipped`. Changes always go through policy again.
- **Reads run side by side** when a step asks for several and policy allows them all; everything else runs
  one at a time.
- **The prompt only grows.** The default model cannot rewind: if any earlier part of the prompt changes,
  Ollama reads everything after the last usable checkpoint again (about 250 tokens a second here). So tool
  results stay whole until the prompt passes 75% of its budget and are then shortened in one go; passages
  travel with the request; the message window moves in batches.
- **Few tools are described.** Words in the chat pick the areas (files, notes, code, images, business, plans);
  `more_tools` adds any other. Plans get every tool, because nobody is there to notice one missing.

### Reply metrics

Each model step is timed by `ReplyClock`: time to first token and total time on a monotonic clock, and
token counts, writing time and load time from Ollama's final chunk. They are stored with the message
(`messages.stats`) and shown under the reply. A figure nobody reported is absent, never estimated.

### Web Studio: the website pipeline

```mermaid
flowchart LR
    U["Understand<br/>the trade"] --> B["Brief<br/>theme, accent"] --> C["Copy<br/>strict JSON"]
    C --> V{"Rules<br/>pass?"}
    V -->|"no: the reason, up to 3 repairs"| C
    V -->|"yes"| F["Photos<br/>4, one at a time"] --> H["Page<br/>and checks"] --> S["Previews"] --> X["Swap in,<br/>keep the old"]
```

- **The model writes content, not code.** It answers in JSON; the page is rendered from a tested
  template, so markup, contrast and accessibility do not depend on an 8B model's mood.
- **Copy is refused, not trusted.** Rules reject invented facts (years, awards, prices, speed promises),
  stock phrases, thin text and repeated services. The model gets the exact words and sentences back.
- **Resumable.** Every finished phase is stored in the order; a restart continues at the next one.
- **Never offline.** A version is built in `<site>/.staging` and swapped in at the end (`swap_in`); the old
  one goes to `versions/<time>/`. The plan of the swap is stored first, so one cut off by a power failure is
  finished on the next start (tested at every move). If a file is locked, everything is moved back. An older
  order cannot be retried over newer work.
- **Revisions are narrow.** The model receives the current copy and one request. Photos are reused unless
  the request is about photos, and an answer identical to the current page is refused.
- **The page is checked** (`sitecheck.py`): headings, images and descriptions, links, landmarks, button
  contrast, no scripts or outside requests, title and description length, weight, contact links.

### Praxis — controlled tool execution (V2 stage 2)

Every action a model takes follows one path:

```
model asks for a tool ──▶ offered? ──▶ arguments valid? ──▶ policy: allow / ask / deny
        ▲                                                         │ ask
        │                                                         ▼
        └── result stored as a `tool` message ◀── run ◀── user approves (or denies / times out)
                         and in the append-only audit log at every outcome
```

- **Offered tools**: only when tools are enabled; file tools only once a folder is allowed;
  tools set to *Never* are not offered at all. File tools' descriptions name the allowed
  folders (without that, models guess paths that do not exist — found in live testing).
- **Policy** (`decide`, in this order): *Never* denies; a **safeguard** asks — a destructive or
  risky call (`safeguards.assess`) or any non-read tool after the model read outside content
  (`untrusted_output`); *Allow* allows; a per-conversation grant allows; otherwise ask. Defaults
  by risk: `read` allow; `write`, `execute`, `network` ask.
- **Approvals** carry a `kind` (`rule`, `danger`, `untrusted`); only `rule` approvals can be
  given "for this conversation" (in-memory grants, revoked when the conversation is deleted).
- **Code tools** (`run_python`, `run_command`) run in `data/workspace` with stdin closed, a 60 s
  limit (process tree killed), a 20 000-character output cap and secrets removed from the
  environment. There is no sandbox: they run as the user.
- **Sandbox**: paths are fully resolved (`..`, symlinks, junctions) and must lie inside an
  allowed folder; `.env*`, keys, `.git`, `node_modules`, virtualenvs and database files are
  never readable, even with approval. `read_file` reads text only, up to 64 KB.
- **Approvals** wait in memory for up to 10 minutes; no answer = denied. If the request goes
  away (Stop, window closed), the approval is withdrawn and audited as `cancelled`.
- **Agent loop**: up to 8 model steps per turn; each step is its own assistant message,
  each result a `tool` message (results capped at 24 000 characters); models that cannot
  use tools fall back to answering without them; a reply with neither text nor tool calls
  is reported as an error rather than shown blank.
- **Audit log** (`audit_log` table): tool, arguments, risk, decision (`allowed`/`approved`/
  `denied`/`blocked`), decided by (`policy`/`user`/`timeout`/`cancelled`), status, result
  size and preview, error, duration. Database triggers forbid `UPDATE` and `DELETE`; entries
  outlive deleted conversations.
- **Context**: tool exchanges are sent back to the model intact; the history window never
  starts with an orphaned tool result, and calls left unanswered are dropped.

Additional stream events in conversations: `approval_required`, `approval_resolved`,
`tool_result`, `assistant_message` (the model continues after results), `notice`.

### Tool calling (V2 stage 1 — plumbing)

`nous` carries tools end to end, but **nothing executes them**:

- `ToolSpec(name, description, parameters)` — a tool offered to the model (function-tool format).
- `ToolCall(id, name, arguments)` — a model's request; arrives as a `tool_call` stream event.
- `ChatMessage` gains `tool_calls` (assistant), `tool_name` and `tool_call_id` (role `tool`).
- `Provider.stream_chat(..., tools=None)`. Ollama: tools and tool history in its native format,
  `message.tool_calls` decoded (object or JSON-string arguments, ids generated when missing),
  "does not support tools" → `400 tools_unsupported`. OpenAI-compatible: fragmented
  `delta.tool_calls` reassembled by index and emitted on `finish_reason` / `[DONE]`.
- Only the stateless `POST /api/chat` accepts `tools`; it streams `tool_call` events and lists
  them in `done.tool_calls`, so a client can run its own loop by sending `tool` results back.
  Validated: names `^[A-Za-z0-9_-]{1,64}$`, object schemas, unique names, at most 64 tools.
- Conversations run tools only through Praxis (above); `/api/chat` only reports them.

### Data model (`data/logos.db`, schema v11 via `PRAGMA user_version`)

- `conversations(id, title, provider, model, origin, activity, created_at, updated_at)` — `origin` is
  `chat`, or `department` for a work order's transcript (not listed as a chat);
  `activity` is a monotonic counter used for recency ordering (timestamps can tie on Windows).
- `messages(id, conversation_id → conversations ON DELETE CASCADE, role (system/user/
  assistant/tool), content, thinking, status, provider, model, error, tool_calls (JSON),
  tool_call_id, tool_name, attachments, citations, stats (JSON), created_at)`
- `audit_log(...)` — append-only (see Praxis); no foreign key, so it outlives conversations.
- Migrations run in order in a transaction; before migrating an existing database it is
  copied to `logos.v<N>-backup.db`. Fresh databases are created at v1 and migrated forward.
- `settings(key, value JSON)` — preferences, and Praxis `permissions`.
- `library_items(id, name, stored_name, kind (dataset/document/image/font), format, size_bytes,
  sha256 UNIQUE, profile JSON, origin (upload/generated), meta JSON, created_at)` — files in
  `data/library`; `messages.attachments` references them.
- `knowledge_sources`, `knowledge_chunks` (with embeddings) and an FTS5 index; `memories`;
  `context_summaries`; `plans` and `plan_steps`; `prospects`, `work_orders`, `sites`, `outreach_drafts`.
- Image models live in `data/models/<name>` with a compiled cache in `data/models/.cache`.

WAL journaling, foreign keys on, a short-lived connection per operation.

### Security

- Binds to `127.0.0.1`; `TrustedHostMiddleware` rejects non-local `Host` headers (DNS rebinding).
- `OriginGuard` refuses POST/PATCH/PUT/DELETE whose `Origin` is not The Logos itself (or
  the Vite dev server), and cross-site requests without one — so another website cannot
  approve a tool action or change permissions.
- No CORS: the UI is same-origin; JSON bodies require `Content-Type: application/json`, so other
  websites cannot drive the API.
- Parameterized SQL only. Model output is rendered as Markdown without raw HTML.
- The UI makes no external requests (system fonts, no CDNs).
- External providers are disabled unless configured; API keys are never stored or returned.

## Frontend (`frontend/`)

React 19 + TypeScript + Vite + Tailwind CSS 4. Runtime dependencies: `react`, `react-dom`,
`react-markdown`, `remark-gfm`.

| Path | Responsibility |
|---|---|
| `src/lib/route.ts` | Where the user is, kept in the address (`#/studio/7`): reload, Back and links work |
| `src/hooks/useChat.ts` | Conversations, messages, send/stop lifecycle (tokens applied once per frame) |
| `src/hooks/useRuntime.ts` | What the computer is doing now; polled only while the window is visible |
| `src/components/ui.tsx` | Shared parts: page header, tabs, status, notice, loading and empty states |
| `src/components/studio/` | Web Studio: brief, build log, live preview, change requests, files |
| `src/lib/highlight.ts` | Code highlighting that only splits text into spans, so code is never altered |

**Design system** (tokens in `src/index.css`). Graphite neutrals carry the interface; each colour means
one state everywhere: bronze *working*, amber *waiting for you*, green *finished*, red *failed*. The
system sans is used throughout and the serif only for the wordmark. Chat loads first; the other
workspaces are separate chunks.
