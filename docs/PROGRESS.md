# Progress

## Performance and reliability of the chat (2026-12-25)

Why replies were slow, and why some never came, is in DECISIONS. Measured with `backend/bench` on the owner's
laptop (Core Ultra 7 258V, Arc 140V, `logos-engineer`, 16K context) with invented data. One run each, so
differences of a few seconds mean nothing.

| Scenario | Before: first word / total | After: first word / total | Model calls | Prompt |
|---|---|---|---|---|
| "hi", model not in memory | 30.8 s / 31.4 s | 11.5 s / 12.5 s | 1 → 1 | 4,426 → 365 tokens |
| Factual question | 15.2 s / 30.4 s | 1.5 s / 12.6 s | 1 → 1 | 4,438 → 377 |
| Three-message chat (total) | 60.5 s | 31.9 s | 3 → 3 | 5,074 → 822 |
| Question the notes answer | 17.0 s / 19.0 s | 2.6 s / 5.2 s | 1 → 1 | 4,731 → 700 |
| Find a fact in a folder | 35.3 s total | 14.5 s total | 3 → 3 | 5,569 → 1,970 |
| Read ten notes, a line on each | 78.7 s total | 66.8 s total | 4 → 4 | 7,497 → 4,224 |
| Ask for a website | 236 s, **no answer** | 38.4 s, handed to Web Studio | 8 → 3 | 6,294 → 2,340 |
| Read a file that does not exist | 61.9 s, **no answer** | 16.1 s | 8 → 3 | 5,778 → 1,945 |

With scripted models, 5 of 6 difficult cases (loop, used-up budget, failing tool, failing last answer, ten
notes) ended without an answer; now none does.

- **Checked in the app**: the model loads when the chat opens, the status line follows the steps, Stop acts at
  once and Ollama stops generating.
- **Not checked live**: a chat interrupting a department at work, phones, chats long enough to be condensed, and image creation.
  The first and third are covered by tests with scripted models only.
- **Tried without gain**: `num_batch` 1024 and 2048 read no faster than Ollama's default.


## Refinement: one coherent product (2026-12-24)

No new sections, models, agents or dependencies. What changed, and why, is in DECISIONS.

- **Interface**: new design system; five workspaces with addresses (Chat, Web Studio, Business, Plans,
  Library); a runtime line in the sidebar (model in memory, GPU share, context, memory in use); model menu with
  sizes; measured speed and context per reply; code highlighting; chats grouped by day; clear loading, empty
  and failure states. The main script went from 543 KB to 460 KB, with the other workspaces loaded on use.
- **Web Studio**: a brief with everything the owner knows; a build log with each phase's output, real
  durations and refused drafts; the live page at desktop and phone width; change requests; files and
  versions.
- **Reliability**: rebuilds no longer take a live site down; swaps are atomic, resumable and reversible;
  an old order cannot overwrite newer work; "done today" uses the owner's day, not UTC.
- **Generated pages**: nothing is hidden until scrolled to; print styles; nine checks on every page.
  Lighthouse (mobile) gave 100 for accessibility, best practices and SEO.
- **Data**: schema v11 (reply metrics; department transcripts separated from chats). Run on a copy of the
  owner's database: all rows identical, 2 chats shown, 81 transcripts filed with their work.
- **A review** of the change found an endless request loop when a chat address was reloaded,
  Settings losing the focus on each update, and several ways a swap could lose files on Windows. All fixed,
  each with a test.

**Known limitations**: see README, Limits.

## Web Studio: second review of the sites (2026-12-03)

- **State found**: Taku's Palm Tree Service had no page (its build kept being interrupted);
  Wavelength's and Sandoval's rebuilds had failed when the server stopped mid-copy; Aqua-Tec's was
  still queued. Every built page's copy failed at least one of the new checks below.
- **Seen in the copy**: speed promises ("quickly", "Fix your roof fast", "Quick fixes"), result
  promises ("Leak-free roofs", "long-lasting", "lasts years", "avoid summer power outages", "no
  surprises"), filler ("done right, no extra steps", "local pros", "No fancy terms"), a language as a
  service ("Spanish-Speaking Support", which got a roof photo), two-word service descriptions beside
  large photos, page titles without the business's name.
- **Fixed in Web Studio**: those promises and fillers are refused (a business open 24 hours may still
  say "anytime"; what the owner wrote may be repeated); services must be kinds of work; service
  descriptions ≥ 10 words and About ≥ 18 words (checked last); the page title gets the name added.
  Page: each service row ends with "Ask about …" (call link, else the contact band); headlines over
  36 characters get a smaller size; the kicker names one town; the contact band speaks as the business.
- All eight sites were queued for rebuilding through Web Studio.
- **New page design** after the owner's three reference HVAC sites: dark hero split on a diagonal
  with the photo, accent pill, two-tone headline, checklist, a quote card over the hero's edge,
  numbered photo cards, a dark "How it works" band, areas as pins. What the references show but we
  cannot know (licence badges, brand logos, review stars, years, 24/7, coupons) is left out; the quote
  card has no form because a static page cannot send one. CSS-only motion (staggered hero entrance,
  scroll reveals via `animation-timeline: view()`, hover lifts), off under reduced motion. Previews
  pass `--virtual-time-budget` so Edge captures the page after the entrance animation.

## Web Studio: review of the built sites (2026-12-02)

Every site in the websites folder was reviewed (copy, photos, page at desktop and 375 px) and fixed;
each one's previous version is in its `versions/` folder and the fix is noted in its `site.json`.
- **Found in the sites**: our lead research on the pages ("high-value projects", "Published email for
  easy contact", "Our updated listing"); invented claims ("generations of roofing knowledge", "trained
  electricians"); photos on the wrong cards (the model reordered its four image prompts: "Roof leak
  repairs" showed pavers, "Lighting" showed a fan); a palm tree service with no palms and a random
  accent (tree and pool trades were unmapped); on phones the header call button wrapped onto two
  lines next to the call bar.
- **Fixed in Web Studio**: research words are refused even when they are in the facts; "generations"
  and "trained" count as invented; each service carries its own `image_prompt`; tree/arborist and
  pool trades have themes; the header call button is hidden on phones (the call bar does its job);
  with no email the phone is the main contact button.
- **Phone previews were wrong**: headless Edge lays a 390 px window out at 518 px, so every
  "mobile" preview was a cropped wider page. Now a 390 px frame, cropped.
- **The sites read as AI-made** (owner's verdict; market research confirmed the tells): a new
  layout and copy rules modelled on real local trade sites (see DECISIONS), then every site rebuilt
  through Web Studio.
- **Three builds had failed** with `CL_OUT_OF_RESOURCES` making photos: the chat model was still
  holding the shared graphics memory. Web Studio now unloads it before photos and retries a failed
  photo once with both models unloaded.

## Hand-off ends the tool phase (2026-12-02)

- After a successful `assign_work` the chat answers instead of polling (it used to run into the
  8-step limit without a reply while the departments worked). Tests: `test_agent.py`.

## Context compaction (2026-12-01)

- Chats, plan steps and department workers fit every prompt to the context size they run at
  (the setting, else the model's own `num_ctx` from Ollama): old tool results become excerpts, and
  a long chat folds older messages into a summary written by the same model (same `num_ctx`, no
  thinking). The latest request and the current turn are always sent whole.
- Schema v10: `context_summaries`. New `compacted` event; the chat shows "Earlier messages condensed
  for the model" with the summary behind Show summary.
- Aimed at running at **16K instead of 32K** on the Arc 140V (shared graphics memory, sluggish
  desktop while generating). Not yet verified live with a real model.

## Current status: Agora C–D — the company: departments, Web Studio, Outreach (2026-12-01)

**Verified accomplishments** (live on a throwaway copy: copied database for knowledge, temporary
websites folder, real Ollama `qwen3:8b` and the real Z-Image engine on the Arc GPU)
- Three names typed into **Web Studio** and built with one press (Crumb & Co Bakery, Northside
  HVAC, Bright Spark Electrical). Handoffs were created automatically; **Outreach drafted for one
  business while Web Studio built the next**, and Sales was sent back "find contact details".
- Trade inferred from the name (recorded as an assumption); design notes found on their own in the
  design lectures (Topic 8.2, 8.3); themes by trade (bakery → editorial, HVAC/electrical → dark
  premium); four photos per site, ~2 min each while the GPU is shared with the chat model.
- Pages: one file, no external requests (checked in the browser), no horizontal scroll at 390 px,
  yellow placeholders for unknown phone/email/address, previews by headless Edge in ~2 s each.
- **Restart mid-build** (twice): the order resumed at its phase — copy not rewritten, and after a
  kill during photo 3 only photos 3–4 were made. Interrupted orders now resume ahead of newer ones.
- Owner flow in the interface: discard (asks first), approve, mark sent → prospect *Contacted*,
  follow-up 2026-12-08, Sales follow-up order queued for that day; pipeline updated in Today.
- Found live and fixed: Edge lingers after its screenshot (no pipes, kill the tree); the model
  invented operating details ("delivered to your door", "locally sourced", "responds promptly to
  emergencies") — now refused with the exact words quoted in the repair; it copied the template's
  photo labels ("hero") — prompts must be descriptions and always carry the trade; "photo for a
  website" made Z-Image paint fake web pages — reworded, UI/text in the negative prompt; outreach
  wrote "Hi [First Name]" and "I saw you in local directories" — both refused; "urgent" as a
  service name tripped the pressure check — now refused only in subjects.
- Automated tests: **backend 463 passed** (+2 skipped), **frontend 83 passed**.

- Paste a list + brand details (2026-12-01): live with `qwen3:8b` — a ChatGPT-style Markdown table
  of HVAC firms imported with phones, towns and listing links kept; Southern Air with "blue and
  orange", "family-owned, friendly" and two facts built first time (4.3 min, no photos): blue accent,
  copy in that voice using only those facts, click-to-call. Schema v9. Tests: backend 475, frontend 85.

**Known limitations**: an 8B model fails the strict copy checks some of the time (its repair can
repeat the rejected answer) — the order fails clearly and **Retry** usually succeeds;
`gpt-oss:20b` can be chosen for Web Studio in Business → Settings. Generated photos can still show
garbled small text (e.g. a thermostat display). Department conversations appear in the chat
history (one per attempt). No web access: contact details come from the owner.

**Next**: Agora E (quotes, invoices, expenses) or G (connections, each approved: OpenStreetMap,
email sending, publishing).

## Images and marketing complete (2026-12-01)

**Verified accomplishments**
- Agora A-B (2026-12-01): live on a throwaway copy with qwen3:8b - 4 businesses imported from CSV;
  'Which prospects have no website?' answered via find_prospects; the daily briefing ran (3 steps,
  3.3 min, tracker + notes) and showed in Today. Found live: steps did not know the date (briefing
  dated yesterday) - plan steps now state it. Real app migrated to schema v7 with backup.
- Planning (2026-12-01): live on a throwaway copy with qwen3:8b — the model proposed a 2-step Solwise
  review, which ran after approval (5.6 min), both steps searched the vault, 11 notes cited. Step
  focus is uneven with an 8B model. Real app migrated to schema v6 with backup.
- Knowledge + Obsidian (2026-12-01): live — Second Brain indexed (55 notes, 221 passages, 26 s);
  "What is the PB outreach pilot?" answered from the notes with citations; "hi" gets none.
- Region edits (2026-12-01): keep the photo's full size (live: 1536x1024 in, 1536x1024 out); large
  object removal still weak with the general model (dedicated inpainting model proposed).
- Image quality (2026-12-01): Z-Image Turbo creates (39 s, high 97 s), Juggernaut edits; real-GPU
  test passes (create on Z-Image, edit on Juggernaut, outside the edit untouched).
- Phone QR code (2026-12-01): live test server, this PC over its Wi-Fi address as the phone — the
  QR link (`http://192.168.1.24:…/phone-login?pair=…`) signed it in; a second scan was refused;
  a signed-in phone cannot make codes (403). Settings → System status → Phone shows it.
- Phone access (2026-11-30): verified over the Wi-Fi address with a test server — no passcode:
  login page / 401; passcode: the app; this PC: no passcode.
- Incognito chats (2026-11-30): live in the browser — a chat with `qwen3:8b` lived only in its
  throwaway folder (real history, Library and database untouched) and was deleted on leaving it.
- Removing objects (2026-11-30): "remove the bridge" with `logos-engineer` on a night-lake photo →
  one `generate_image` edit (35 s); the dock is gone, night, moon and treeline untouched.
- Launcher fix (2026-11-30): the icon restarts a server older than the code (live: the stale V1 server
  was replaced, the database migrated v1 → v4 with backups).
- Images in the Library (PNG/JPG/WebP, fonts), attachments and drag-and-drop in chat, images shown
  inline (uploads, charts from code, generated images), vision models receive images.
- Local image generation on the GPU: from a description, from a reference image, editing a region.
  Real-GPU test (opt-in `LOGOS_TEST_GPU=1`) passes: edits change only the edit area (outside: mean
  pixel change < 0.5).
- Marketing kit: brand settings tab; `compose_marketing` produces exact-size posts for eight formats
  with exact text, brand fonts and colours, logo and a call-to-action button.
- Live with `qwen3:8b` in the browser: "Make an Instagram post…" → `generate_image` (36 s, no text
  in the prompt) → `compose_marketing` (0.3 s) → a finished 1080×1080 post with the exact headline,
  subline and button; both steps allowed automatically and audited. A reference image attached in
  chat was used via its library id by a model without vision (variation in 24 s).
- Live migrations v3 → v4 with backup.
- Automated tests: **backend 438 passed** (+1 GPU test passing on demand), **frontend 52 passed**.

**Known limitations**: one image model (Juggernaut-XL); no dedicated inpainting model (edits are
masked image-to-image); image creation pauses chat models on the shared GPU; local quality is below
top cloud services; reference images guide composition, not exact product identity.

**Next**: stage 4 — knowledge and RAG over the Library (needs: `sqlite-vec`, an embedding model).

## Library of Alexandria complete (2026-12-01)

**Verified accomplishments**
- Settings → Library of Alexandria (and a sidebar shortcut): drag-and-drop or chosen uploads with
  progress, search, filter by data sets / documents, per-item detail (columns with types and
  statistics, first rows, sheets, headings, opening text, storage path), confirmed deletion.
- Formats: CSV, TSV, Excel (.xlsx), JSON, JSONL, PDF, Markdown, text. 50 MB per file; duplicates
  recognised; unsupported and unreadable files refused cleanly.
- Model access: `library_catalog`; library readable but never writable; pandas available.
- Live: the test database migrated v2 → v3 with a backup (7 conversations, 44 messages kept);
  CSV uploaded through the Library tab; Excel, PDF and Markdown through the API; a duplicate
  recognised; Excel detail showed both sheets, typed columns and statistics. `qwen3:8b` was
  asked for revenue per region: it read the catalogue, wrote pandas code with the exact library
  path, the run asked first (untrusted-content safeguard), and after **Allow once** it answered
  West 6,622.25 · South 6,279.75 · East 5,944.00 · North 5,604.75 — matching an independent check.
- Automated tests: **backend 293 passed** (1 skipped), **frontend 39 passed**, typecheck clean.

**Not built yet**: showing charts in the chat; searching inside documents (stage 4 RAG);
`.xls` and `.docx`.

**Next**: stage 4 — knowledge and RAG over the Library (needs: `sqlite-vec`, an embedding model).

## V2 stage 3 complete — tools that change things (2026-12-01)

**Verified accomplishments**
- `write_file`, `run_python`, `run_command` through the Praxis path, with bounded execution
  (workspace, 60 s, output cap, scrubbed environment, process-tree kill).
- Allow with safeguards (destructive actions and post-reading actions always ask), "Allow for
  this conversation", a confirmation when switching a tool to Allow, code shown in approvals.
- Live with Ollama in the browser (test folder and test data):
  1. Switching `run_command` to Allow showed the warning; nothing saved until confirmed.
  2. Asked for free disk space: four commands ran **without asking** as the model corrected
     its own wrong property name; answer ~235 GB; all audited "allowed by your rules".
  3. Asked to delete `reading-list.md`: `Remove-Item` **stopped for approval** despite Allow
     ("Safeguard: this deletes files or folders"), no "for this conversation" option; **Deny**
     worked; a following harmless command after a folder listing also asked (untrusted-content
     safeguard). The file survived.
  4. `write_file` showed path, mode and content; **Allow for this conversation**; the follow-up
     file was then written without asking, audited "allowed for this conversation".
- Found live and fixed: code tools did not know the allowed folders (relative paths pointed
  into the workspace).
- Automated tests: **backend 268 passed** (1 skipped), **frontend 33 passed**, typecheck clean.

**Known limitations**: no sandbox; safeguards are pattern tripwires; command output is not
treated as untrusted; audit status `ok` means the tool ran (a command's own exit code is in
its result).

**Next**: stage 4 — knowledge and RAG (needs decisions: `sqlite-vec`, embedding model download),
or the remaining stage 0 items (token-aware context, model capability discovery).

## V2 stage 2 complete — Praxis core (2026-11-30)

**Verified accomplishments**
- Foundations: schema v2 (tool messages, append-only audit log) with pre-migration backup;
  Origin guard against cross-site writes. Migration rehearsed on a copy of the real database
  (1 conversation, 20 messages): everything preserved, integrity ok.
- Praxis: tools with risk levels and argument validation; file sandbox (allowed folders only,
  traversal and junction escapes blocked, protected files hidden); allow/ask/deny policy with
  untrusted-content escalation; approvals with timeout and withdrawal; audit of every outcome.
- Agent loop in conversations (up to 8 steps), tool exchanges persisted and replayed as context.
- Interface: tool cards with live status, approval cards (Allow once / Deny), Settings →
  Permissions (tools on/off, allowed folders, per-tool modes) and Settings → Activity (audit).
- Live with Ollama in the browser: `qwen3:8b` listed an allowed folder (protected `.env` hidden),
  asked to read `reading-list.md`, waited for approval, read it after **Allow once** and answered
  correctly; Activity showed every step. `logos-reasoning` asked to read the decoy `.env`; even
  after approval the sandbox refused it and the model reported it could not access the file.
- Two issues found live and fixed: models were not told the allowed folders (they guessed
  paths); a model's unparseable tool call produced a blank reply (now explained).
- Automated tests: **backend 174 passed** (1 skipped: symlink creation needs admin; the
  junction test covers that escape), **frontend 30 passed**, typecheck clean.

**Not verified live**: the Deny button against a real model (covered by backend and component
tests); runs surviving a closed window (deliberately deferred).

**Next implementation task — stage 3**: tools that change things (write files, run Python and
terminal commands), each approval-gated by default. Needs the owner's decision on unsandboxed
execution first. Remaining stage 0 items: token-aware context, model capability discovery.

## V2 stage 1 complete — tool-calling plumbing (2026-11-30)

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
