# Decisions

Each entry: decision — reason. Newest first within each group.

## Opening sequence (2026-11-30)

- **One deliberate exception to "no unnecessary animation"**, requested by the owner: a ~4 s
  opening sequence ("The Logos awakens") that joins the themes — Euclid's inscribed hexagon and
  an astrolabe with Greek numerals (ancient), circuit traces carrying a pulse (transhuman), and
  ΛΟΓΟΣ resolving out of Greek letters and binary (wisdom from the machine).
- **Bounded**: once per launch (`sessionStorage`), skippable by any click or key (the key is not
  typed into the composer), and not shown with `prefers-reduced-motion`. The app loads behind it.
- **SVG + CSS only**, no animation library. Strokes use `pathLength=1` so every line draws with
  the same two keyframes.
- **JS timers start on the first animation frame** — found in browser testing: CSS animations
  begin only when the page paints, so a late first paint let the JS letter-decode finish before
  the drawing started. Sharing the first frame as the clock keeps them in step.
- **Desktop splash (`assets/splash.ps1`)** — on request, the sequence also plays directly on the
  desktop when launched from the icon, like a classic application splash. Native WPF via
  Windows PowerShell (no WebView2 or other dependency); a frameless, transparent, topmost
  window with an obsidian card. Same geometry and timeline as the web version, animations
  started on `ContentRendered` for the same synchronisation reason.
- **The splash is never on the critical path** — separate hidden process; failures are logged
  to `%TEMP%\logos-splash.log` and ignored; readiness is polled with a non-blocking
  `HttpClient` so the animation never stalls; it holds on "Awakening…" until the server
  answers (90 s cap). The launcher waits for it (20 s cap) and opens the app with `?intro=0`
  so the in-app sequence does not replay. Skipped when Windows animations are off.
- **The script is saved as UTF-8 with BOM** — Windows PowerShell 5.1 reads BOM-less scripts as
  ANSI, which would corrupt the Greek letters.

## V2 stage 1 — tool-calling plumbing (2026-11-30)

- **Report tool calls, never execute them, until Praxis exists** — executing anything needs the
  permission, approval and audit layer (stage 2). Stage 1 only moves tools and tool calls
  between the API and providers.
- **Tools only on the stateless `/api/chat`** — conversations stay tool-free so the chat UI and
  stored history are unchanged; no database migration in this stage.
- **Provider-neutral types** (`ToolSpec`, `ToolCall`, extended `ChatMessage`), with each provider
  serialising its own wire format; `ChatMessage.as_dict()` was removed for that reason.
- **Tool messages identify their call by `tool_name` and/or `tool_call_id`** — Ollama matches by
  name, OpenAI requires the id; the API accepts both and the OpenAI provider rejects a tool
  result without an id (`400`).
- **Malformed tool calls fail loudly** (`502 invalid_upstream_response`) rather than being
  dropped, and models without tool support give `400 tools_unsupported`.
- **Live evidence**: all 8 installed Ollama models report the `tools` capability; `qwen3:8b`
  and `logos-reasoning` (gpt-oss) completed a two-turn round trip through `/api/chat`.

## V1 (2026-11-30)

### Backend

- **Replaced `database.py` with `backend/mnemosyne`** — the old module built SQL by string
  interpolation, ignored its parameters and failed 9 of its tests. Rewritten with bound
  parameters only, FK cascade, WAL, `PRAGMA user_version` schema versioning.
- **Connection per operation** — SQLite connections are cheap; avoids sharing one connection
  across FastAPI's thread pool and event loop.
- **`activity` counter for recency ordering** — Windows clock resolution made `updated_at`
  values tie, giving nondeterministic "most recent first" order.
- **Database at `data/logos.db`** (configurable via `LOGOS_DATA_DIR`) — replaces the
  root-level `test.db`; `data/` is git-ignored.
- **App factory `create_app(config, registry)`** — tests inject a temp data dir and a fake
  provider instead of monkeypatching `httpx.AsyncClient` globally.
- **Provider protocol (`backend/nous`)** — `list_models()` + `stream_chat()` yielding typed
  events. The API and UI only see provider-neutral types, so providers are interchangeable.
- **Ollama is the default and only provider unless configured** — an OpenAI-compatible
  provider is registered only when `LOGOS_OPENAI_BASE_URL` is set. It covers local servers
  (LM Studio, llama.cpp) and cloud APIs. No data goes to an external service without that
  explicit configuration; the UI labels non-local providers as external.
- **Provider configuration via environment, preferences via SQLite** — endpoints and keys are
  trusted backend configuration (not editable from the browser); user preferences are.
- **Unified NDJSON event stream** (`start`/`thinking`/`delta`/`done`/`error`) for both the
  persistent and the stateless `/api/chat` endpoint. Replaces the raw Ollama passthrough so the
  frontend does not depend on a provider's wire format.
- **Validation before streaming** — unknown model → `400`, unreachable provider → `503`, as
  regular JSON errors, and nothing is stored.
- **Cancellation by client disconnect** — Stop aborts the fetch; the server closes the upstream
  stream (stopping Ollama) and persists the partial reply as `cancelled`. Verified live: the
  upstream closes within ~1 s. No separate cancel endpoint is needed.
- **`/api/health` is backend liveness only** — previously it returned 503 when Ollama was down,
  which made "backend down" and "Ollama down" indistinguishable. Provider status is in `/api/status`.
- **Reasoning ("thinking") stored separately** from the answer, and excluded from context.
- **Context window = system prompt + last N usable messages** (default 20); failed or
  in-progress replies are excluded; cancelled partial replies are included.
- **`TrustedHostMiddleware`** — protects the unauthenticated local API from DNS rebinding.
- **anyio instead of pytest-asyncio** — anyio already ships with Starlette; one fewer dependency.
  pytest moved to the `dev` dependency group.
- **`python -m pytest` / `python -m backend.main`** — Windows Application Control blocks the
  `pytest.exe` shim on the development machine; module invocation avoids launcher executables.

### Frontend

- **React 19, Vite 8, Tailwind CSS 4, TypeScript 7** — current stable toolchain at build time.
- **Minimal runtime dependencies**: `react-markdown` + `remark-gfm` only. No router, no state
  library, no syntax highlighter (code blocks are styled and copyable).
- **No external requests** — system fonts (Palatino Linotype, Segoe UI, Cascadia) instead of
  web fonts or CDNs.
- **Built UI served by the backend** — one process, one port, same origin, no CORS.
- **Conversations are created lazily** on the first message, so "New conversation" never leaves
  empty entries; a conversation created for a message the server rejects is removed again.
- **Streaming tokens are applied once per animation frame** to keep Markdown re-rendering cheap.
- **One generation at a time** — a single local GPU; the model selector and composer are locked
  while a reply streams. Switching conversations does not interrupt it.
- **Deletion requires a confirmation dialog** (human approval for destructive operations).

### Tooling

- **Local Git repository** initialised with a baseline commit of the as-found state.
- **`start.ps1` / `start.cmd`** — dependency check, conditional frontend build, Ollama check,
  port check, health wait, browser launch.

## Pre-V1 (kept)

- Python 3.12, FastAPI, uv, HTTPX, Pydantic, pytest — unchanged.
