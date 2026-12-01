# Roadmap

## V1 — Usable local hub ✅

Launch the app, choose a local model, hold a streaming conversation, stop generation, close and
reopen, and find previous conversations. See [PROGRESS.md](PROGRESS.md).

## V2 — Controlled tools, knowledge, agents

Every model action follows one path: tool registry → permission policy → user approval →
execution → audit log.

| Stage | Scope | Status |
|---|---|---|
| 0 | Foundations: schema v2 ✅, Origin/CSRF checks ✅; token-aware context, model capability discovery, runs decoupled from HTTP (deferred to stage 6) | Partly done |
| 1 | Tool-calling plumbing in Nous and `/api/chat` | ✅ Done |
| 2 | Praxis core: registry, policy, approvals, audit log, agent loop, UI; read-only tools first | ✅ Done |
| 3 | Write/execute tools: file write, Python, terminal — Allow with safeguards (web fetch deferred) | ✅ Done |
| 3b | Library of Alexandria: uploads, profiles, browse, model access (pandas, Excel, PDF) | ✅ Done |
| 3c | Poiesis: images in chat, local image generation (text, reference, edit), marketing kit | ✅ Done |
| 4 | Knowledge: embeddings, ingestion of the Library, hybrid FTS5 + vector search, RAG with citations, approved memories | ✅ Done |
| 5 | Obsidian: vault indexing, read tools, approved writes to a `Logos/` folder | ✅ Done |
| 6 | Planning: structured plans, plan approval, resumable step runner, schedules (roles deferred) | ✅ Done |

Decisions awaiting approval: vector dependency (`sqlite-vec`), embedding model download,
Obsidian vault path and write access, web access. (Code execution: decided — Allow with safeguards.)

## Agora — the business (owner's priority)

| Stage | Scope | Status |
|---|---|---|
| A | Business window, Today, daily briefing (a scheduled plan) | ✅ Done |
| B | Prospects and customers: pipeline, follow-ups, activity log, CSV import, agent tools | ✅ Done |
| C | Departments + Web Studio: work orders, handoffs; business name → one-page site (copy, 4 Z-Image photos, previews) | ✅ Done |
| D | Outreach: personalised drafts in the owner's style, compliance footer, approve / mark sent, follow-ups via Sales | ✅ Done |
| E | Money: quotes, invoices (PDF), expenses, monthly report | Planned |
| F | Marketing calendar: scheduled posts with branded images | Planned |
| G | Connections, each approved: OpenStreetMap (businesses without sites), email, publishing | Planned |

## V1.x — Hardening and polish (candidates)

- Regenerate / edit-and-resend a message
- Search conversation history
- Export a conversation (Markdown / JSON) and database backup
- Syntax highlighting in code blocks (lazy-loaded)
- Token-aware context trimming (use model context length instead of message count)
- Per-conversation system prompt
- Browser E2E tests automated (e.g. Playwright) rather than manual

## Future modules

Designed for, not yet built. Each becomes a package under `backend/` with its own router.

| Module | Domain |
|---|---|
| **Nous** | Intelligence and reasoning — *V1: provider abstraction, context management* |
| **Mnemosyne** | Memory and knowledge — *V1: conversation persistence*; next: notes, document retrieval |
| **Praxis** | Automation and execution (tool use, scheduled workflows; requires approval gates) |
| **Techne** | Software engineering assistance |
| **Sophia** | Education and research |
| **Agora** | Business management |
| **Arete** | Personal development |
| **Genesis** | Neural network experimentation |
