# THE LOGOS — Agora Departments: Development Handoff

*Paste this whole document into the agent that will build it. It is self-contained.*

## Mission

The Logos is the owner's private, local-first AI hub (motto: *Reason. Wisdom. Action.*). Its business
module, **Agora**, should run a small **web-design agency as a team of AI departments** that work side
by side and hand work to each other like departments in a real business:

> Find local businesses without a website → build each one a polished site → offer it to them by
> email → follow up → win the client.

The owner's experience must be: **type a business name, press one button, and the business moves
through the company by itself** — the site gets built, the outreach email gets drafted, the follow-up
gets scheduled — stopping only where the owner must approve something.

Build this **end to end**: backend, interface, tests, live verification, documentation, Git
checkpoints. Do not stop at recommendations.

## Where things stand (verify before relying on it)

Repository: `C:\Users\ajorg\LocalAI\Projects\TheLogos` (Git, branch `main`, GitHub remote
`aJorge2002/TheLogos`, private). Read `AGENTS.md`, `README.md` and everything in `docs/` first —
they are accurate and kept current. Latest work: commit `bfadda6` (Agora A–B). Schema version **7**.

**Machine**: Windows 11, Intel Core Ultra 7 258V, Intel Arc 140V GPU (shares 32 GB RAM, up to 16 GB
for graphics), Python 3.12 via `uv`, Node.js, Ollama, Microsoft Edge.

**Stack**: FastAPI backend (`backend/`, binds `127.0.0.1:8000`), SQLite `data/logos.db` (single source
of truth, `PRAGMA user_version` migrations with an automatic backup before each), React 19 +
TypeScript + Vite + Tailwind 4 frontend (`frontend/`, built to `frontend/dist`, served by the backend).

**Modules that already exist and that you must build on — not rebuild**:

| Module | What it gives you |
|---|---|
| `backend/nous/` | Model providers (Ollama default; OpenAI-compatible only if configured). `OllamaProvider.embed()`. Local chat models: `qwen3:8b` (fast, reliable tool use), `logos-coder` (= qwen3:8b, 32k context), `mimo-v2.6:9b` / `logos-engineer` (vision), `gpt-oss:20b` / `logos-reasoning` (best reasoning, slow, 12.8 GB). |
| `backend/praxis/` | **Every model action goes through Praxis**: tool registry → policy → approval → run → audit log (append-only, DB triggers). `agent.py` (`run_turn`, `ToolRuntime`), `tools.py` (`Tool`, `ToolContext`, risks `read`/`create`/`write`/`execute`/`network`, `Tool.needs` to offer tools only when useful), `policy.py`, `safeguards.py`, `approvals.py` (`ApprovalBroker`, per-approval timeouts), `planner.py` (plans: propose → approve → resumable step runner, schedules, per-plan model). |
| `backend/api/chat.py` | `begin_turn(app, …)` — **one shared agent turn** used by chats, incognito chats and plan steps (memories, knowledge passages, tools, approvals, audit). Reuse it for every department's model work. |
| `backend/mnemosyne/` | Store (`store.py`), Library of Alexandria (`library.py`), knowledge (`knowledge.py`: hybrid FTS5 + embeddings over Library documents and the Obsidian vault `C:\Second Brain`; `search`, `relevant`, citations; memories), knowledge tools. |
| `backend/poiesis/` | Image engine (`engine.py`): **Z-Image Turbo** creates (≈40 s per 1024 px image, `quality="high"` ≈ 97 s at 1280 px), **Juggernaut-XL** edits regions; one model in GPU memory at a time; `ImageRequest`, `generate_image` tool, brand kit (`brand.py`), `compose_marketing`. |
| `backend/agora/` | `prospects.py` (`Prospects`: pipeline found → site_built → contacted → replied → won/lost, next action, follow-up date, notes, activity log with origin user/agent, CSV import), `tools.py` (`find_prospects` read; `add_prospect`, `update_prospect` write → ask; the daily briefing plan). `api/business.py` (`/api/business/today`, `/api/business/briefing`, `/api/prospects…`). |
| Frontend | `BusinessDialog.tsx` (tabs Today, Prospects), `PlansDialog.tsx`, `KnowledgePanel.tsx`, `ToolCallCard.tsx`, `App.tsx` (sidebar: New conversation, Incognito chat, Business, Plans). |

**Design references already in the Library of Alexandria** (items 12–28, all named `Design ref - …`):
14 website/app screenshots (Allbirds, H&M, Vimeo, Square "Professionals", Hark Pro, Alloy) and three
design lectures as PDFs (*Topic 8.1 What is Design*, *8.2 Design Patterns*, *8.3 Design Principles*),
which are indexed in knowledge. The owner's vault also has the note
`Library/Human-written outreach emails for PB Automations.md` — the owner's own outreach style.

## The owner's decisions (do not re-ask)

- **Prepares, you approve.** Anything that sends, posts, or spends waits for the owner. Records the
  owner explicitly asked a department to change (e.g. "Build" → stage *Site built*) may be updated by
  that department and are logged with origin `agent`.
- **Local only for now.** No email sending, no publishing, no web scraping. Outreach produces
  drafts the owner copies and sends; the owner marks them sent. Connections (OpenStreetMap search for
  businesses without websites, SMTP sending, publishing, Refero MCP for design research) come later,
  each only with the owner's explicit approval and configuration in `.env`.
- **Input is only the business name.** The website department must not need the owner to point it at
  references, styles or lectures — it uses them on its own.
- **All websites in one folder**: `C:\Users\ajorg\Documents\Logos Websites\`, one subfolder per
  business (configurable via `LOGOS_SITES_DIR`).
- **Four photos per site** (hero + one per main service), made locally with Z-Image (~3 min per site).
- **Departments work side by side** (concurrently) **and together** (they hand work to each other).
- Models are chosen per department (default `qwen3:8b`; the owner can pick `gpt-oss:20b` for copy).

## What to build

### 1. The company: departments, work orders, handoffs

Model Agora as a company with departments that share one **work-order board**:

| Department | Job | Hands off to |
|---|---|---|
| **Director** (operations) | Oversees the floor: daily briefing (extend the existing briefing plan with department status), notices stuck or failed orders, can open orders for other departments when the owner asks in chat ("build sites for every found prospect without a website"). Never acts outside its own tools. | any |
| **Sales** (prospects) | Owns the prospect tracker (exists). Qualifies new businesses (category, town, has website?) when only a name is given. | Web Studio |
| **Web Studio** (website builder) | Business name in → finished site out (see §2). | Outreach |
| **Outreach** (communications) | Personalised email draft per business with the site preview, offer and legal footer (see §3); after the owner marks it sent, schedules the follow-up. | Sales (follow-up) |

Data (schema **v8**, with the existing backup-before-migrate mechanism):

- `work_orders(id, department, kind, prospect_id → prospects ON DELETE CASCADE, input JSON, status
  ['queued','running','waiting_owner','done','failed','cancelled'], progress TEXT, result JSON, error,
  parent_id → work_orders (the order that handed this one off), created_by ['owner','agent'],
  attempts, created_at, started_at, finished_at)`.
- `sites(id, prospect_id UNIQUE, slug, folder, status ['building','ready','failed'], theme, model,
  content JSON, created_at, updated_at)`.
- `outreach_drafts(id, prospect_id, site_id, subject, body, status ['draft','approved','sent','discarded'],
  created_at, updated_at, sent_at)`.
- `settings` key `agora`: agency profile used by Outreach — owner's name, agency name, reply email,
  **postal address** (legally required in commercial email), offer/price text, follow-up delay (days),
  auto-handoff on/off per department, model per department.
- Remember: `backend/tests/test_library.py::test_v2_database_is_migrated_with_a_backup` builds a v2
  database by dropping newer tables — add the new tables to its drop list.

Runtime:

- A `Company` (e.g. `backend/agora/company.py`) owning **one async worker per department**, started in
  the app lifespan next to the knowledge sync and plan runner. Departments run **concurrently**; within a
  department, one order at a time. GPU contention is already handled (Ollama queues requests; the image
  engine has a lock).
- **Resumable**: on startup, `running` orders go back to `queued` (or resume from the last finished
  phase stored in `progress`/`result`).
- **Handoffs**: when an order finishes, its department creates the next order for the next department
  with a structured handoff payload (e.g. Web Studio → Outreach: site folder, preview path, headline,
  services, what's still missing such as a phone number). Auto-handoff is on by default and can be
  switched off per department. A department may also send work **back** with a reason (e.g. Outreach
  finds no contact details → Sales order "find contact details"; Outreach finds the site lacks a
  services section → Web Studio revision order).
- Every department's model work goes through `begin_turn` / Praxis, so the policy, approvals and audit
  apply. Approvals for unattended department work use the long timeout already used by plans (12 h)
  and must be answerable from the interface (as in `PlansDialog.tsx`).
- Chat tools (so the owner can delegate in plain language): `assign_work(department, prospect_ids |
  business_names, kind)` — risk `create` (only queues work); `company_status()` — read.

### 2. Web Studio: business name → finished website

Pipeline per order (each phase stored, so a restart resumes at the right phase):

1. **Understand the business.** Look up the prospect (create it if only a name was given). If the
   category is unknown, infer it from the name; if it is ambiguous, pick the likeliest and record the
   assumption in the site's `content.notes` (the owner can correct it and rebuild).
2. **Design brief — automatic, no owner input.** Retrieve, via the existing knowledge search, the
   relevant passages from the three design lectures (principles, patterns) and apply them. Encode the
   patterns seen in the reference screenshots as a small set of **themes** chosen by trade, e.g.
   *Light editorial* (Allbirds/Square: big photo hero, two CTAs, service tiles, three-value band, dark
   footer), *Bold dark premium* (Vimeo: dark background, glowing image cards, four-icon feature row),
   *Clean minimal* (Hark/Alloy: centred forms, soft gradients — for the contact block). Never copy the
   reference brands' text, images or logos; they are inspiration for layout and rhythm only.
3. **Copy.** The department model returns strict JSON: business name, tagline, hero headline (≤ 8
   words), sub-headline, 3–4 services (title + 2-sentence description), 3 reasons to choose them, about
   paragraph, area served, 3 FAQs, CTA labels, SEO title/description, 4 image prompts (photographic,
   no text in images). Validate it; retry once with the validation error; then fail clearly.
   **Never invent facts**: no fake reviews or testimonials, no made-up awards, years in business,
   prices, licences or phone numbers. Unknown contact details become clearly marked placeholders
   (e.g. `[Add phone number]`) and are listed in the handoff as missing.
4. **Photos.** Four Z-Image photos (hero landscape, three services), standard quality, saved as
   optimised JPEG (≈ 1600 px wide max). One image at a time through the existing engine.
5. **Build.** A single responsive, accessible, fast `index.html` with inlined CSS (no external
   requests, no trackers, system font stacks or bundled fonts), semantic HTML, alt text, good contrast
   (≥ 4.5:1), mobile-first layout, a click-to-call button when a phone is known, a `mailto:` contact
   section (no form back-end), `LocalBusiness` JSON-LD with **only known facts**, Open Graph tags,
   favicon. Use the owner's brand kit only for the "Site by …" credit line, not for the client's site.
6. **Preview.** Screenshot the page with headless Microsoft Edge
   (`msedge --headless=new --screenshot=… --window-size=1440,2200 file:///…`), plus a mobile one
   (390 px wide). Fall back gracefully if Edge is unavailable.
7. **Save** to `C:\Users\ajorg\Documents\Logos Websites\<business-name-slug>\`:
   `index.html`, `images\`, `preview.png`, `preview-mobile.png`, `site.json` (content, theme, model,
   prompts, assumptions, created time), `README.txt` (how to publish: any static host). Rebuilding
   keeps the previous version in `versions\<timestamp>\`. Never write outside this root (resolve paths
   and refuse escapes; reuse the ideas in `praxis/files.py`).
8. **Finish.** Mark the prospect *Site built* (origin `agent`, logged), record the site, hand off to
   Outreach.

### 3. Outreach: draft, approve, send yourself, follow up

1. Read the handoff, the prospect, `site.json`, the agency profile, and — automatically — the owner's
   outreach style note in the vault (`Human-written outreach emails for PB Automations.md`) via
   knowledge search. Write like the owner: short, human, specific to the business, no hype.
2. Draft: subject (≤ 60 characters), body (≤ 150 words) that mentions something specific about their
   business, says a site was built for them, links or attaches the preview (the owner sends it), states
   the offer, one clear call to action, and the **compliance footer** (owner's name, agency, postal
   address, "Reply 'no thanks' and I won't contact you again."). No false urgency, no misleading
   subject lines.
3. Save to `outreach_drafts` and as `outreach\<date>.md` in the site folder; status *draft*;
   order status `waiting_owner`.
4. Owner actions in the interface: edit, **Approve**, **Copy** (subject/body), open the site folder,
   **Mark sent** → prospect stage *Contacted*, follow-up date = today + delay, activity logged; the
   follow-up then appears in the daily briefing and the Sales department's queue. **Discard** ends it.
5. Nothing is ever sent by The Logos in this version.

### 4. Interface

Turn **Business** into a full page (not a dialog) reached from the sidebar, with tabs:

- **Floor** — the company at a glance: one column per department (queued / working / waiting for you /
  done today), work-order cards with live progress ("Web Studio · Crumb & Co · Photos 2 of 4"),
  handoff arrows/links between orders, failures with **Retry**, and everything waiting for the owner.
- **Today** (exists) — add department status to it.
- **Prospects** (exists) — add "Build site" and "Draft outreach" actions per prospect and in bulk.
- **Web Studio** — one input: *Business name* → **Build**. Queue below with progress; finished sites as
  cards with the preview image, **Open site** (opens `index.html` in the browser), **Open folder**,
  **Rebuild**, the assumptions it made, and what's missing.
- **Outreach** — drafts waiting for review, with edit/approve/copy/mark-sent/discard; sent history.
- **Settings** (within Business) — agency profile, offer, follow-up delay, auto-handoff switches, model
  per department, the websites folder (read-only display of `LOGOS_SITES_DIR`).

Poll for progress (the existing pattern is 2–5 s polling); keep everything usable at phone width
(the app is reachable from the owner's phone on the home Wi-Fi).

## Rules (from `AGENTS.md` and lessons learned on this machine)

- **Test-driven**: tests first, minimal change, run tests, commit a local Git checkpoint after each
  verified milestone (suggested: v8 + Company; Web Studio; Outreach; interface; live verification).
- Run everything with `.\test.ps1`; backend alone with `uv run python -m pytest` (**never**
  `pytest.exe` — Windows Application Control blocks `.exe` shims, including `optimum-cli.exe`).
- Tests must not touch the real database, Ollama or GPU: `create_app(config, registry)` with a temp
  data dir and `FakeProvider` (`backend/tests/conftest.py`); fake image engine as in
  `test_poiesis.py` (`FakeEngine`); point `LOGOS_SITES_DIR` at a temp folder. The real image engine is
  tested only with `LOGOS_TEST_GPU=1`.
- Several tests pin the exact list of offered tools (`test_praxis.py`, `test_api_tools.py`,
  `test_agent.py`) — update them deliberately when adding tools.
- Every SQL statement uses bound parameters; column names in dynamic UPDATEs come from allow-lists.
- Never weaken the audit log, the approval policy or the safeguards. **Never approve The Logos's own
  approval prompts yourself** — that is the owner's decision (an attempt to do so is correctly blocked).
  For live tests of unattended flows, use a throwaway copy of the app (temporary data dir, as in
  `TestClient(create_app(AppConfig(data_dir=tmp)))`) where the test harness may approve; never in the
  owner's real app.
- Models don't know the date: put today's date into every department prompt (plan steps already do).
- Small models drift on long multi-step prompts: keep each department step narrow, use strict JSON
  outputs with validation and one repair retry.
- Windows specifics: write Python patch scripts to files rather than long bash heredocs (escapes get
  mangled); set `PYTHONIOENCODING=utf-8` when printing model output; restart the owner's app via
  `explorer.exe "%OneDrive%\Desktop\The Logos.lnk"` (the launcher restarts a server older than the
  code and migrates the database with a backup); do not start long-lived servers from your own tool
  session (they die when the session ends).
- Never send data to external services; no new network access; no new heavy dependencies (Edge for
  screenshots and Pillow for images are already available). Ask the owner before adding any
  dependency, download or connection.
- Update `docs/PROGRESS.md`, `docs/DECISIONS.md`, `docs/ROADMAP.md` (Agora stages C–D →
  done), `AGENTS.md` (layout) and `README.md` (how to use the departments).

## Live verification (before calling it done)

On a **throwaway copy** (temporary data dir, sites root in a temporary folder, real Ollama and GPU):

1. Type three names — e.g. "Crumb & Co Bakery", "Northside HVAC", "Bright Spark Electrical" — and
   press Build for all three at once.
2. Confirm Web Studio and Outreach run **side by side** (Outreach drafts for the first site while Web
   Studio builds the second), handoffs are created automatically, and the Floor shows it live.
3. Open each `index.html`: correct trade, four relevant photos, no invented facts, placeholders for
   unknown contacts, good on a 390 px viewport, no external requests (check the network panel).
4. Read each outreach draft: specific, ≤ 150 words, compliance footer present, matches the owner's
   style note.
5. Restart mid-build: the order resumes at its phase; finished phases are not repeated.
6. Mark one draft sent: the prospect becomes *Contacted* with a follow-up date, and it appears in
   Today.
7. Then, in the owner's real app (after restarting it), check the Business page loads, the folder
   `Documents\Logos Websites` is created, and **leave all approvals and sending to the owner**.

## Definition of done

The owner opens **Business → Web Studio**, types a business name, presses **Build**, and — without
pointing at any reference — gets a finished, honest, good-looking one-page site in
`Documents\Logos Websites\<business>\`, then an outreach draft in **Outreach** waiting for approval;
the departments work concurrently and hand off to each other, the **Floor** shows the whole company,
the whole suite of automated tests passes, docs are updated, and every milestone has a local Git
commit (push only when the owner says so).
