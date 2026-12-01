# Architecture

The Logos V1 is a single local process: a FastAPI server that exposes a JSON/NDJSON API and
serves the built React interface. It talks to Ollama on the same machine and stores everything
in one SQLite file.

```
Browser (React UI)  ──HTTP──▶  FastAPI (127.0.0.1:8000)
                                 ├── api/        routers: system, conversations, chat
                                 ├── nous/       providers ──HTTP──▶ Ollama (127.0.0.1:11434)
                                 │                          └─▶ OpenAI-compatible (opt-in)
                                 └── mnemosyne/  SQLite: data/logos.db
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
| `nous/base.py` | Provider protocol, data types, provider error hierarchy |
| `nous/ollama.py` | Ollama adapter (`/api/tags`, streaming `/api/chat`) |
| `nous/openai_compat.py` | OpenAI-compatible adapter (`/models`, streaming `/chat/completions`) |
| `nous/context.py` | Builds the message list sent to the model |
| `nous/registry.py` | Configured providers; first one is the default |
| `api/system.py` | `/api/health`, `/api/status`, `/api/models`, `/api/settings` |
| `api/conversations.py` | Conversation CRUD |
| `api/chat.py` | Streaming chat, persistence of replies, cancellation |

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

### Tool calling (V2 stage 1 — plumbing only)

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
- Conversations never offer tools. Execution, permissions, approvals and auditing are stage 2
  (Praxis); tool messages are not yet persisted (the `messages.role` constraint still excludes `tool`).

### Data model (`data/logos.db`, schema v1 via `PRAGMA user_version`)

- `conversations(id, title, provider, model, activity, created_at, updated_at)` —
  `activity` is a monotonic counter used for recency ordering (timestamps can tie on Windows).
- `messages(id, conversation_id → conversations ON DELETE CASCADE, role, content, thinking,
  status, provider, model, error, created_at)`
- `settings(key, value JSON)`

WAL journaling, foreign keys on, a short-lived connection per operation.

### Security

- Binds to `127.0.0.1`; `TrustedHostMiddleware` rejects non-local `Host` headers (DNS rebinding).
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
