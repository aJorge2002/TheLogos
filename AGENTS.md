# Project Conventions

Guidance for anyone (human or AI agent) working on The Logos.

## Layout

- `backend/` — Python 3.12 FastAPI application (the only server process).
  - `app.py` application factory · `main.py` entry point · `config.py` environment configuration
  - `mnemosyne/` SQLite memory (conversations, messages, settings), Library, knowledge (`knowledge.py`:
    indexing, hybrid search, memories; `tools.py`: search_knowledge, remember, Obsidian note tools)
  - `nous/` intelligence providers (Ollama, OpenAI-compatible), context management
  - `praxis/` tool execution: tools, file sandbox, policy, safeguards, approvals, agent loop,
    `planner.py` plans (propose → approve → resumable step runner, schedules)
  - `agora/` business: prospects and customers (`prospects.py`), business tools and the daily briefing (`tools.py`);
    the company — work orders, sites, drafts, agency profile (`orders.py`), department workers and handoffs
    (`company.py`), Sales and Director (`departments.py`), Web Studio (`webstudio.py`, page themes in
    `sitebuilder.py`, checks on the finished page in `sitecheck.py`), Outreach (`outreach.py`)
  - `poiesis/` making things: image engine (OpenVINO GenAI), generate_image, brand kit, compose_marketing
  - `api/` HTTP routers (system, conversations, chat, incognito, praxis, library, brand, knowledge, plans, business, company, phone) · `security.py` cross-origin guard
  - `incognito.py` incognito chats: a throwaway database/Library/workspace per chat, content-free audit
  - `tests/` pytest suite
- `frontend/` — React + TypeScript + Vite + Tailwind CSS. Built to `frontend/dist`, which the backend serves.
- `docs/` — user guide, architecture, roadmap, progress, decisions, demo script.
- `start.ps1` / `start.cmd` — Windows launcher. `test.ps1` — full test suite.

## Rules

- SQLite (`data/logos.db`) is the single source of truth for conversations and settings.
- Every SQL statement uses bound parameters. Never interpolate input into SQL.
- External services are reached only through providers in `backend/nous`, configured by
  environment variables (`.env`). No provider other than local Ollama is enabled by default.
  Never send application data to an external service without explicit configuration.
- The server binds to `127.0.0.1:8000` and rejects non-local `Host` headers. The only exception is opt-in
  phone access (`backend/phone.py`): this PC's private addresses, and a passcode for every other device.
- Secrets live only in the environment / git-ignored `.env`; never in code, SQLite, or API responses.
- Typed API schemas use Pydantic models (`backend/schemas.py`); frontend mirrors them in `frontend/src/api/types.ts`.
- Errors are JSON with `detail` and `status` fields (plus `code` for provider errors).
- Chat replies stream as NDJSON events (`start`, `thinking`, `delta`, `tool_call`, `approval_required`,
  `approval_resolved`, `tool_result`, `assistant_message`, `notice`, `compacted`, `done`, `error`).
- Every prompt is fitted to the context size it runs at (`nous/context.py`): older tool results are
  shortened, then older messages are folded into a stored summary (`nous/compaction.py`, table
  `context_summaries`). Stored messages are never changed by this.
- Numbers shown to the user are measured or reported by the provider (`nous/metrics.py`), never estimated;
  an unknown one is left out.
- Interface: use the tokens in `frontend/src/index.css` and the parts in `components/ui.tsx`. A colour
  means a state (bronze working, amber waiting for the user, green finished, red failed), nothing else.
- Web Studio writes only to a site's `.staging` folder until the new version is finished.
- Destructive operations (e.g. deleting a conversation) require explicit user confirmation in the UI.
- Every model action goes through Praxis (registry → policy → approval → run → audit). Never add a
  tool that bypasses it; safeguards (`praxis/safeguards.py`) must keep asking even when a tool is allowed.
- The audit log is append-only (database triggers); never weaken that.

## Workflow

- Write tests → implement the minimal change → run tests → commit a local Git checkpoint.
- Run everything with `.\test.ps1`. Backend alone: `uv run python -m pytest`.
  (Use `python -m pytest`: Windows Application Control blocks the `pytest.exe` shim on this machine.)
- The real image engine is tested only with `LOGOS_TEST_GPU=1` (uses the GPU for about a minute).
- Tests must not write to the real websites folder: `AppConfig(data_dir=tmp)` puts sites in `<tmp>/websites`.
- Tests must not touch the real database or a real Ollama: use `create_app(config, registry)` with a
  temporary data directory and a fake provider (`backend/tests/conftest.py`).
- Update `docs/PROGRESS.md` and `docs/DECISIONS.md` when milestones land or decisions change.
- Do not scan `.venv`, `venv`, or `node_modules`.
