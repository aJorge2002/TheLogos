# Progress

## Current status: V2 stage 1 complete — tool-calling plumbing (2026-11-30)

**V1 capability audit** (2026-11-30): conversation persistence, model selection, streaming and
cancellation, and the Ollama provider are implemented and verified; the OpenAI-compatible
provider is implemented but unverified against a real server. Cross-session memory, tool
calling, code/terminal/file/web access, ingestion, embeddings, vectors, RAG, Obsidian,
planning, permissions and audit logging were not implemented. No system prompt claims any
of them.

**Stage 1 verified accomplishments**
- Tool specs, tool calls and tool results flow through `nous` for Ollama and OpenAI-compatible
  providers (streamed, fragment reassembly, id generation, argument decoding, error mapping).
- Stateless `POST /api/chat` accepts and validates `tools`, streams `tool_call` events, and
  accepts tool results back. Nothing is executed by the server.
- Live: `qwen3:8b` and `logos-reasoning` each called `list_directory`, received a (fixed,
  non-executed) result and answered from it. Conversation streaming re-checked unchanged.
- Automated tests: **backend 108 passed** (21 new), **frontend 16 passed**, typecheck clean.

**Next implementation task — stage 2 (Praxis core)**: tool registry, permission policy,
approvals, append-only audit log and the agent loop, starting with read-only tools.
Prerequisites from stage 0 that stage 2 needs: schema v2 (tool messages, runs, audit),
Origin/CSRF protection for the approval endpoint, and runs decoupled from the HTTP request.

## V1 complete (2026-11-30)

### Audit findings at takeover (2026-11-29)

- Tests: **13 passed, 9 failed** (not 12/2 as previously reported). All failures were in
  `backend/database.py`, which built SQL by string interpolation and ignored its parameters.
- No Git repository. Database not wired into the API. No frontend.
- Docs described an API that no longer matched the code; `ROADMAP.md`/`DECISIONS.md` contained
  non-ASCII punctuation but were valid UTF-8 (the "encoding issues" were a PowerShell
  display artifact; files are now plain UTF-8).
- Ollama reachable with 8 models (the handoff said 6).
- Stray `venv/` (Python 3.13, pytest only) beside the real `.venv/`, and a legacy `test.db`
  in the root — both left in place, git-ignored, unused.

### Verified accomplishments

**Phase 1 — Recovery**
- Local Git repository with `.gitignore` (secrets, databases, dependencies, builds) and `.gitattributes`.
- Clean test baseline; legacy failing module and its tests replaced.

**Phase 2 — Mnemosyne**
- SQLite store: create, list (most recent first), get, rename, delete (cascade), message
  persistence, settings, statistics, interrupted-reply recovery.
- Persistence across application restarts — automated test and live browser check.

**Phase 3 — Nous**
- Provider abstraction; Ollama default; opt-in OpenAI-compatible provider.
- Model selection and validation, NDJSON streaming, reasoning separation, error mapping
  (unreachable 503, timeout 504, unknown model 400, bad upstream 502), context window,
  temperature and `num_ctx`.
- Cancellation verified live against Ollama: upstream closed within ~1 s, partial reply stored.

**Phase 4 — Interface**
- Chat, streaming, Stop (button and Esc), new conversation, history sidebar with rename and
  confirmed delete, model selector, Markdown, copyable code blocks, settings, system status,
  responsive drawer layout, loading/empty/error states.

**Phase 5 — System management**
- Backend and Ollama connectivity, available models, active model, context configuration,
  provider configuration, storage status — `/api/status` and the System status panel.

**Phase 6 — Release**
- `start.ps1` / `start.cmd` verified (fresh build, Ollama check, health wait, restart).
- Browser E2E (built-in browser, real Ollama, `qwen3:8b`): streamed reply with Markdown and code
  block; Stop mid-generation → "Stopped"; server killed and restarted → conversation intact;
  backend down → unreachable banner; Ollama unreachable → degraded status, disabled composer,
  clear message; rename; delete with confirmation; mobile layout and drawer.
- Automated tests: **backend 87 passed, frontend 16 passed**, typecheck clean.

### Outstanding issues / limitations

- Context is trimmed by message count, not tokens; very long messages can exceed a model's window.
- No automated browser E2E suite (verification was manual in the built-in browser).
- The text caret indicator renders on its own line below streaming Markdown (cosmetic).
- Stray `venv/` and root `test.db` can be deleted by the owner when convenient.

### Next implementation task

V1.x: regenerate/edit-and-resend, then history search. See [ROADMAP.md](ROADMAP.md).
