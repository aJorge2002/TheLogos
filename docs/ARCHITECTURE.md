# Architecture

The Logos is a single local process: a FastAPI server that exposes a JSON/NDJSON API and
serves the built React interface. It talks to Ollama on the same machine and stores everything
in one SQLite file.

```
Browser (React UI)  ──HTTP──▶  FastAPI (127.0.0.1:8000)
                                 ├── api/        routers: system, conversations, chat
                                 ├── nous/       providers ──HTTP──▶ Ollama (127.0.0.1:11434)
                                 │                          └─▶ OpenAI-compatible (opt-in)
                                 ├── praxis/     tools → policy → approval → run → audit
                                 ├── poiesis/    image engine (OpenVINO GenAI, GPU) · marketing kit
                                 └── mnemosyne/  SQLite: data/logos.db (+ audit log)
```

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
| `nous/ollama.py` | Ollama adapter (`/api/tags`, streaming `/api/chat`) |
| `nous/openai_compat.py` | OpenAI-compatible adapter (`/models`, streaming `/chat/completions`) |
| `nous/context.py` | Builds the message list sent to the model |
| `nous/registry.py` | Configured providers; first one is the default |
| `api/system.py` | `/api/health`, `/api/status`, `/api/models`, `/api/settings` |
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

### API

| Method & path | Purpose |
|---|---|
| `GET /api/health` | Backend liveness `{status, version}` |
| `GET /api/status` | Backend, providers (reachability, model count), storage, settings |
| `GET /api/models` | Models from all providers; `503` if no provider is reachable, `status: "partial"` if some are |
| `GET /api/settings` · `PATCH /api/settings` | Preferences |
| `GET /api/conversations` · `POST /api/conversations` | List (most recent first) / create |
| `GET /api/conversations/{id}` | Conversation with messages |
| `PATCH /api/conversations/{id}` | Rename |
| `DELETE /api/conversations/{id}` | Delete (cascades to messages) |
| `POST /api/conversations/{id}/messages` | Send a message, stream the reply (NDJSON) |
| `POST /api/chat` | Stateless streaming chat (nothing stored); accepts `tools` and tool-call history |
| `GET /api/tools` | Tools with risk, effective mode and whether they are offered |
| `GET /api/permissions` · `PATCH /api/permissions` | Tools on/off, allowed folders, per-tool modes |
| `GET /api/approvals` · `POST /api/approvals/{id}` | Pending approvals / approve or deny one |
| `GET /api/audit?limit&before_id` | Audit log, newest first |

Interactive documentation: <http://127.0.0.1:8000/docs>.

### Chat lifecycle

1. Validate the conversation, resolve provider and model (`400` unknown model, `503` provider
   unreachable) — **before** anything is stored or streamed.
2. Store the user message; auto-title the conversation from the first message.
3. Build context: system prompt + the last *N* usable messages (`context_max_messages`).
4. Insert the assistant message with status `streaming`, then stream events:
   `start` → `thinking`* / `delta`* → `done` | `error`.
5. On completion the message becomes `complete`; on a provider failure, `error` (partial text kept).
6. **Cancellation**: when the client disconnects (Stop button), Starlette cancels the response.
   The generator closes the upstream stream in a shielded scope — which makes Ollama stop
   generating — and stores the partial reply as `cancelled`.
7. On startup, any message still `streaming` (process killed mid-reply) becomes `interrupted`.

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

### Data model (`data/logos.db`, schema v4 via `PRAGMA user_version`)

- `conversations(id, title, provider, model, activity, created_at, updated_at)` —
  `activity` is a monotonic counter used for recency ordering (timestamps can tie on Windows).
- `messages(id, conversation_id → conversations ON DELETE CASCADE, role (system/user/
  assistant/tool), content, thinking, status, provider, model, error, tool_calls (JSON),
  tool_call_id, tool_name, created_at)`
- `audit_log(...)` — append-only (see Praxis); no foreign key, so it outlives conversations.
- Migrations run in order in a transaction; before migrating an existing database it is
  copied to `logos.v<N>-backup.db`. Fresh databases are created at v1 and migrated forward.
- `settings(key, value JSON)` — preferences, and Praxis `permissions`.
- `library_items(id, name, stored_name, kind (dataset/document/image/font), format, size_bytes,
  sha256 UNIQUE, profile JSON, origin (upload/generated), meta JSON, created_at)` — files in
  `data/library`; `messages.attachments` references them.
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
| `src/api/` | Typed client, NDJSON stream reader, API types |
| `src/hooks/useChat.ts` | Conversations, messages, send/stop lifecycle (per-frame token batching) |
| `src/hooks/useSystem.ts` | Status polling (30 s), models, settings |
| `src/components/` | Sidebar, ChatView, MessageItem, Markdown/CodeBlock, Composer, ModelSelector, SettingsDialog, Dialog, Splash (opening sequence) |
| `src/index.css` | Design tokens and Markdown styles |

Design tokens: obsidian `#111111`, charcoal `#242424`, aged ivory `#E8E2D5`, muted bronze
`#B49B6A`; serif headings (Palatino Linotype), sans body (Segoe UI), mono (Cascadia).

## Module map (future)

V1 implements **Mnemosyne** (memory) and **Nous** (intelligence) as backend packages. Future
modules — Praxis, Techne, Sophia, Agora, Arete, Genesis — are expected to be added as further
packages under `backend/` with their own routers, reusing the provider registry and the store.
