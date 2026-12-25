# Decisions

Each entry: decision — reason. Newest first within each group.

## Performance and reliability of the chat (2026-12-25)

- **A reply always ends in an answer** — it stopped after 8 tool steps with an error, whatever it had found;
  one live request had read eight different notes. Raising the number would only have moved the wall. The
  budget is now 32 steps and 15 minutes, standstill ends it much earlier, and either way the model gets one
  call without tools. If that fails, the reply is written from the record of what was done.
- **The beginning of the prompt never changes within a chat** — `logos-engineer` is a hybrid model that
  cannot rewind, so a changed prompt is read again from the last checkpoint. Shortening the previous
  tool result at every step cost about 20 s per step. Results now stay whole until 75% of the budget is used.
- **Results are never shortened before the model has seen them** — with several calls in one step, all but the
  last were cut to 1,200 characters, and the model read them again.
- **Tools are chosen by words, not by a model** — describing all 20 took about 4,000 tokens for every "hi". A
  second model call to classify requests would cost what it saves. A missed word costs one short step
  (`more_tools`). The tool list only grows during a chat, for the reason above.
- **No reasoning for simple messages** — choosing the tool for a website request took 69 to 175 s with
  reasoning and 4 s without, with the same choice. Long messages and problems to work out keep it; Settings
  can force it either way. In a chat, reasoning over 8,000 characters is cut short.
- **Websites are handed over** — the model preferred to design them itself for minutes. The prompt says who makes
  them whenever `assign_work` is available, and the reply after a hand-off is told only to report it.
- **Notes do not stand in for a folder** — asked to look in a folder, the model quoted a similar note. Passages
  are not added when a message names a folder or file.
- **Chats go first** — departments use another model on the same chip. They wait during a chat, and start over
  if they had not begun to write. Work already being written finishes, because discarding it costs more.
- **History messages: 60 instead of 20 by default** — condensing by count made a model call every ten messages
  in chats that filled a fraction of the context. Size is what matters, and it is still checked.
- **Code tools get their full minute** — the loop stopped them after 30 s although they promise 60, and lost the output.
- **`num_batch` stays at Ollama's default** — larger values were measured and did not help.

## Refinement: one coherent product (2026-12-24)

- **Rebuilds are staged and swapped in** — a rebuild used to archive the live page first and then work for
  ten minutes; one that failed or was interrupted left the business without a site (one real site was in
  that state). A version is now made in `<site>/.staging`; the live one is replaced only at the end.
- **A revision changes what is asked** — `revise_site` existed but nobody could ask for one, and it rewrote
  the whole page and made four new photos. The model now gets the current copy with the request, photos are
  reused unless the request mentions them, and an unchanged answer is refused. A colour in the request sets
  the accent directly, because a rule is more dependable there than a model.
- **The page is checked after it is built** — the copy had many checks, the page none. A failed check is
  shown and logged but does not fail the order: the template is ours, so a failure is a bug to fix here,
  not something another try by the model would repair.
- **Nothing on a generated page waits for a scroll to be visible** — sections used to fade in on scroll and
  were blank in print and full-page captures. They now only move.
- **Department transcripts are not chats** (schema v11, backup first) — every build attempt created a
  conversation, and 81 of the owner's 83 "chats" were such transcripts. They are kept whole and opened from
  the build log.
- **Metrics are measured or absent** — token counts, writing time and load time come from Ollama, other
  times from a monotonic clock. GPU load is not shown: Windows has no dependable figure for a shared
  integrated GPU. The share of a model placed on the GPU is, because Ollama reports it.
- **Workspaces have addresses, without a router** — five routes do not justify a dependency; a small hash
  parser gives reload, Back and links. Web Studio, Plans and Library moved out of a tab and two dialogs;
  no section was added.
- **One meaning per colour** — bronze was heading, button, selection and status at once, so it said nothing.
  It now means "working". The serif stays on the wordmark.
- **Highlighting without a library** — about 60 lines that split code into spans and never alter it, instead
  of a dependency larger than the rest of the chat.

## Handing work off ends the tool phase (2026-12-02)

- Seen live (conversation 15): after `assign_work` opened order #1 for eight sites, the chat model
  spent its remaining steps polling `Get-Process python` and listing the workspace, hit the
  8-step limit and never answered. The builds themselves ran on in the background.
- Tools that start background work carry `hands_off=True` (today: `assign_work`). Once one
  succeeds, the rest of that turn is offered no tools, so the next step is the answer. A failed
  hand-off (bad arguments) keeps the tools so the model can try again. The tool's result also
  says there is nothing to check yet.

## Context compaction (2026-12-01)

- **Trim first, summarise only when needed, in the same chat** — the laptop's integrated GPU also
  draws the screen, so a smaller context (16K) keeps the computer responsive; a summary call on
  every reply would add the load back. A new linked chat was rejected: plans, approvals, workspace
  and incognito chats are all keyed by conversation.
- **Size is estimated, pessimistically** (characters ÷ 3.5, images 768) — Ollama's own counts are
  unreliable with cached prefixes. Compact at 75% of the prompt budget, down to 50%.
- **The summary runs at the chat's `num_ctx`** — any other value makes Ollama reload the model.
- **Never fails a turn**: a failed or slow summary (90 s silent / 4 min total) falls back to leaving
  the oldest messages out, with a notice. An oversized request is refused with a clear error.
- **16K target, not 8K**: the tool definitions alone take ~4,300 tokens. Sending fewer tools per
  turn (to make 8K usable) is deferred. *(Done on 2026-12-25, see above.)*

## Pasted lists and what the owner knows about a business (2026-12-01)

- **Paste a list** (Prospects): a Markdown table (e.g. from ChatGPT), rows copied from a spreadsheet,
  or CSV — parsed without a model, columns matched by common names (company, area, phone…).
  Markdown links are kept in the business's notes as its source and are never opened.
  "Build sites for these N" follows. Same endpoint as the CSV import.
- **In chat**, `assign_work` takes `businesses` with their details, so a pasted table keeps phones
  and towns. A new business gets everything; a known one only has **empty fields filled** — nothing
  entered before is overwritten without the user's approval (that stays `update_prospect`, which asks).
- **Brand details per prospect** (schema v9, backup first): `brand_colors`, `personality`, `facts`.
  Web Studio turns the colours into the accent (adjusted until button text keeps ≥ 4.5:1 contrast;
  a neutral is used only when it is the only colour named), writes in the given personality, and may
  state the given facts: the invented-facts check accepts claims found in them and still refuses
  every other.

## Agora stages C–D: the company — departments, Web Studio, Outreach (2026-12-01)

- **Agora runs as a company**: Director, Sales, Web Studio and Outreach share one work-order board
  (schema v8: `work_orders`, `sites`, `outreach_drafts`, backup first). One async worker per
  department: departments run **side by side**, each works on one order at a time. GPU contention
  is left to Ollama's queue and the image engine's lock.
- **Handoffs are orders**: a finished order creates the next one (`parent_id`, `created_by=agent`)
  with a structured payload (Web Studio → Outreach: site, preview, headline, services, what is
  missing). Departments can send work **back** with a reason (no site → Web Studio; no contact
  details → Sales). Auto-handoff is on by default and can be switched off per department; the same
  work is never queued twice for one business.
- **Resumable by phase**: finished phases live in the order's `result` (understand, brief, copy,
  each photo, page, previews); on startup running orders are queued again and skip what is done.
- **Model work goes through `begin_turn`** in the order's own conversation, with no tools offered
  (narrow steps, strict JSON, one repair retry with the validation error, then a clear failure),
  a 16k context, today's date in every prompt, and the 12 h approval timeout used by plans.
  Department actions that are not model calls (writing a site, moving a prospect to *Site built*)
  are written to the append-only audit log as `agora.<department>.<action>`.
- **Web Studio needs only the name**: the trade is inferred (assumptions recorded); the design
  brief comes from the design lectures in the Library via knowledge search; the reference
  screenshots are encoded as three themes (editorial, premium dark, clean minimal) chosen by trade
  — layout and rhythm only, never their text, images or logos. Contrast ≥ 4.5:1 is tested.
- **No invented facts**: copy is rejected if it states years, awards, reviews, prices, licences,
  phone numbers, guarantees, rankings or operating details nobody gave. Unknown contacts become
  visible `[Add …]` placeholders and are listed as missing; JSON-LD carries only known facts.
  Our lead research (listings, "high-value", a published email, search results) is refused even
  when it sits in the prospect's facts: it is for the agency, never the customer (2026-12-02).
- **Each photo is described with its service** (`hero_image_prompt`, `services[].image_prompt`), not
  in a separate list: the model reordered the list and cards showed the wrong work (2026-12-02).
- **Photos get the graphics memory**: before the photos Web Studio asks Ollama to unload its chat
  model (`keep_alive: 0`), and a failed photo is tried once more with both models unloaded — the
  Arc 140V shares memory between them (CL_OUT_OF_RESOURCES seen live, 2026-12-02).
- **Sites look like local businesses' sites, not AI templates** (market research 2026-12-02: AI
  tells are equal glowing cards, icon trios, centred dark heroes and copy that fits any business;
  real trade sites lead with the town, the trade and a big phone number). One layout: area top bar,
  name as a wordmark, split hero with the phone as the main button, a strip of known facts,
  numbered service rows with alternating photos, a local note beside "About us", a dark contact
  band. No "Why choose" section. Copy that uses stock phrases ("tailored", "seamless", "expert",
  "peace of mind", "all your … needs") is refused, and a known town must be named near the top.
  Photos are prompted as candid phone shots on the job.
- **Department model calls have a stall and a total limit** (2026-12-03): no output for 3 minutes,
  or one answer over 15 minutes, fails the order with a hint to restart Ollama. Seen live: after a
  graphics fault (Ollama: "GPU discovery watchdog timed out") the model trickled tokens on the
  processor, so the 300 s per-read timeout never fired and a build sat for 30 minutes. Chat is not
  limited: the owner watches it and has Stop.
- **Web Studio copy repair reports every problem at once** (2026-12-04): qwen3:8b fixes exactly what
  it is told, so one problem per answer used up the four tries before later ones (an about's length)
  came up. What the copy says (stock phrases, invented facts, research notes, the same work twice,
  the town in more than one service, lengths) goes back in one numbered message; malformed JSON or
  missing fields still stop at once. Minimums sit near what is asked (services 16 words, about 32)
  because the model writes just over whatever the minimum is. Facts and the personality line are
  both filtered for research notes ("Neighbors recommend…" became "Neighbors say our work looks
  good"). Photos name a tradesperson with tools in the prompt itself: Z-Image Turbo ignores negative
  prompts, and a spa photo came back with a man bathing in it.
- **The page follows the owner's reference trade sites** (2026-12-03), replacing the 2026-12-02
  rows-and-strip layout: dark diagonal hero, quote card, photo cards, steps band. The references'
  trust devices (badges, brands, stars, years, coupons, "24/7") are not copied: they would be
  invented facts. No quote form (a static page cannot send it). Motion is CSS only — pages run no
  scripts — and respects `prefers-reduced-motion`.
- **No promises about speed or results, services are kinds of work** (2026-12-03): "quickly",
  "fast", "leak-free", "long-lasting", "no surprises" and filler like "done right" are refused like
  invented facts; a language or "family-owned" goes in the highlights, not the services. Thin text
  (service < 10 words, About < 18) is refused after the content checks. The page title always carries
  the business's name (fixed in code, not asked of the model).
- **Phone previews are framed**: headless Edge will not lay out narrower than ~518 px, so the phone
  preview renders the page in a 390 px iframe and crops to it.
- **Sites are single self-contained files**: inline CSS, system fonts, local JPEGs (≤ 1600 px),
  data-URI favicon, no scripts, no external requests (served with a CSP that forbids them).
  Saved to `LOGOS_SITES_DIR` (default `Documents\Logos Websites`), one folder per business;
  paths are resolved and escapes refused; rebuilds keep the old version in `versions/`.
- **Previews with headless Edge**, its own temporary profile. Seen live: Edge writes the
  screenshot and then lingers — so no pipes, watch for the file, then end Edge's process tree.
- **Outreach never sends**: it drafts (≤ 60-character subject, ≤ 150 words, no pressure words,
  the owner's style note found automatically) and adds the compliance footer itself. Approval is
  refused while `[Add …]` placeholders remain or the opt-out line is missing; *Mark sent* (after
  approval) moves the prospect to *Contacted*, sets the follow-up date and queues a Sales follow-up
  for that day, which asks Outreach for a follow-up draft if they have not replied.
- **Chat delegation**: `assign_work` (risk `create`: it only queues work, via a Director order)
  and `company_status` (read); offered whenever the company is available.
- **Business is a page**, not a dialog: Floor, Today, Prospects, Web Studio, Outreach, Settings;
  polling 2.5–5 s; usable at phone width. Sites open through the app (`/api/company/sites/{id}/site/…`)
  so they also open on the phone.

## Agora stages A–B: Today, daily briefing, prospects (2026-12-01)

- **Owner's direction**: a web-design agency engine — find businesses without a website, build
  them sites, offer them; around it customers, money, marketing and a daily briefing. Local only
  for now; the agent prepares, the owner approves. Stages A (Today + briefing) and B (prospects)
  first; site builder, outreach drafts, money, marketing calendar and connections follow.
- **Plans can use their own model** (Plans → Edit → Model): an 8B model drifted on multi-step work.
- **Prospects** (schema v7, backup first) follow the agency's pipeline: found → site built →
  contacted → replied → won / lost; next action, follow-up date, notes, and an **activity log**
  recording every change and who made it (the user, or the agent after approval).
- **Agent tools**: `find_prospects` (read; offered once a prospect exists); `add_prospect` and
  `update_prospect` change records, so they **ask first** (risk `write`), as the owner chose.
  Incognito chats can look prospects up but not change them.
- **The daily briefing is a plan** (kind `briefing`, weekdays 08:00): follow-ups due → open tasks
  from the notes → the briefing. It is proposed for review like any plan; **Today** shows its
  latest result. It reads only — no note is written — so it needs no approvals to run unattended.
- **CSV import** matches common column names (business/company, type/industry, address/city,
  phone, email, website/url) and skips rows whose name and location already exist.
- **Business window** (sidebar, with a badge for follow-ups due): Today (briefing, pipeline,
  follow-ups, replies, plans needing you) and Prospects (filters, add, import, edit, notes,
  history; delete asks twice).

## Planning — V2 stage 6 (2026-12-01)

- **Owner's choice**: scheduled plans run while The Logos is open (no Windows scheduled task); a
  run missed while it was closed happens once on the next start.
- **The model proposes, the user approves**: `propose_plan` (risk `create`) only stores a proposal.
  The Plans window shows it to review, edit, approve or reject; nothing runs before approval.
- **Every step is an ordinary turn** (`begin_turn`, shared with chats and incognito): same memories,
  knowledge, tools, permission policy, safeguards, approvals and audit. Steps run in the plan's own
  conversation ("Plan: …"), so everything they did is in the history.
- **Approvals in unattended steps wait 12 hours** (chats: 10 minutes) and appear in the Plans
  window; the plan shows "Needs your approval" meanwhile. Approvals now carry their own timeout.
- **Resumable**: step state is in SQLite (schema v6); after a restart the interrupted step runs
  again, finished steps never repeat, and later steps see earlier results in their prompt.
- **Pause** stops after the current step; **cancel** stops now; a failed step stops the plan.
- **No recursion, no incognito**: plan steps are not offered `propose_plan`; incognito chats
  cannot propose plans (a plan would outlive the chat).
- Schedules: `daily HH:MM`, `weekdays HH:MM`, `weekly <day> HH:MM`, `every N hours`, or once.
- Status updates only set allow-listed columns; all values are bound parameters.
- Roles (different models per step) deferred: a plan runs with the model of the chat it came from.

## Knowledge and Obsidian — V2 stages 4–5 (2026-12-01)

- **Owner's choices**: embedding model `qwen3-embedding:0.6b` via Ollama (local, 0.6 GB); vault
  *Second Brain* (`C:\Second Brain`); writes only in its `Logos/` folder, each one approved.
- **No vector database**: passages and float32 embeddings live in SQLite (schema v5, backup first);
  meaning search is one numpy matrix product, exact words use FTS5 (bm25); results are merged by
  reciprocal rank fusion. `sqlite-vec` is not needed at personal scale.
- **Automatic passages need cosine >= 0.55**, measured on the owner's vault: questions the notes
  answer scored 0.60–0.77; chit-chat and general questions 0.30–0.48 (a guessed 0.45 would have
  added notes to "hi"). Meaning-only matches below 0.25 are dropped from search.
- **Citations** are numbered across a turn (automatic passages first, then `search_knowledge`
  results) and stored on the reply (`messages.citations`); notes open in Obsidian (`obsidian://`).
- **Passages are marked as the user's content, not instructions**, and knowledge tools that read
  documents or notes count as untrusted output (riskier tools then ask).
- **Memories**: `remember` is a write (asks); memories are listed and editable in Settings; all of
  them go into every chat's system prompt. Incognito chats can read knowledge but cannot remember
  or write notes (write tools are not offered there).
- **Tools appear only when useful** (`Tool.needs`): `search_knowledge` once something is indexed,
  note tools with a vault, `write_note` only when writing is enabled; small models choose better
  from shorter lists. Embedding-only models are hidden from the chat model list.
- **Sync**: at startup, after Library uploads/deletions, after a written note, and every 5 minutes
  (Obsidian edits); only changed files are re-embedded (sha256). Whole vault (55 notes, 221
  passages): 26 s.

## Region edits keep the photo's full size (2026-12-01)

- Found live: an edit of a 1280 px image came back at 1024 px, centre-cropped to the nearest
  standard shape. Now edits **inpaint only the masked area**: the box plus context is cut out of the
  photo at full resolution, scaled to ~1 megapixel (multiples of 64, same shape), repainted, scaled
  back and blended in through a soft mask. The result has the original's exact size; pixels outside
  the cut-out are the original, exactly; small boxes get more detail (enlarged up to 4x).
- **Known limit, measured**: removing a *large* object (a bicycle filling most of the frame) with
  the general SDXL model repaints the box as a new scene (strength 1), and a quick colour pre-fill at
  lower strength left a flat panel. The proper fix is a dedicated inpainting model (SDXL Inpainting
  0.1, ~7 GB) — proposed to the owner, not installed.

## Image quality: Z-Image Turbo creates, Juggernaut edits (2026-12-01)

- **Owner's request**: the best image quality this laptop can handle. Owner approved downloading
  Z-Image Turbo and FLUX.2 klein 4B (both Apache 2.0) to compare against Juggernaut-XL.
- **Measured here** (1024 px, same four prompts and seeds, 8-bit, Arc 140V): Juggernaut 37 s/image;
  FLUX.2 klein 13 s (4 steps), clean but slightly over-sharpened; **Z-Image Turbo 39 s (9 steps), the
  most photographic** (skin texture, light, food). Chosen for creating; klein kept on disk, unused.
- **OpenVINO GenAI 2026.5 cannot inpaint with Z-Image, FLUX.2 or Qwen-Image**, so region edits stay
  with Juggernaut (SDXL). One model in memory at a time; switching unloads the other.
- **One pipeline for creating and variations**: Z-Image's text-to-image pipeline cannot be built
  from a shared one, but image-to-image at strength 1 from a blank image gives the identical result
  (verified pixel for pixel), so only one copy of the model is loaded.
- **Quality**: draft 6 steps (32 s), standard 9 (39 s), high 9 steps at 1.25x width/height
  (1280 px, 97 s). 1440 px took 149 s: too slow for a default. Z-Image ignores negative prompts
  (no guidance); `remove` still uses them on Juggernaut.
- Converted locally from the original safetensors with optimum-intel 2.3 in a throwaway
  environment (deleted with the 46 GB of originals); compiled cache rebuilt on first use.
- Qwen-Image (20B) skipped: minutes per image here, and its strength (text) is done by typesetting.

## Phone QR code: scan to connect and sign in (2026-12-01)

- **Owner's request**: easier to connect a phone; a QR code from the app, which also signs the
  phone in (chosen over a code that only holds the address).
- Settings → System status → Phone → *Show QR code* calls `POST /api/phone/pair`, which answers
  only to this PC (loopback) and only when phone access is on. The code holds
  `http://<this PC>/phone-login?pair=<128-bit code>`: it works once, for 5 minutes, at most 5
  outstanding. The passcode itself is never in the code. Nothing is on screen until asked for.
- The link answers with a small page that sets the usual 30-day cookie and moves on to `/` by meta
  refresh, not a redirect: a camera app's link may not count as a same-site navigation, and the
  cookie is SameSite=Strict.
- QR images are made on the server by `segno` (pure Python, no dependencies). Turning phone access
  on still needs `phone-access.ps1` (firewall changes need administrator approval).

## Phone access on the home Wi-Fi (2026-11-30)

- **Owner's request**: use The Logos from a phone on the same Wi-Fi. Off by default.
- **On means**: listen on all interfaces; accept as host names only this PC's own private IPv4
  addresses; every request that does not come from this PC needs the passcode (`backend/phone.py`),
  asked on a tiny server-rendered page (no frontend change) and remembered 30 days by an
  HttpOnly, SameSite=Strict cookie holding an HMAC of the passcode (a new passcode signs all out).
- **Lockout**: 5 wrong passcodes per device per 15 minutes, 20 overall per hour.
- **Firewall rule for private networks only**, created by `phone-access.ps1` with administrator
  approval; the script offers (with confirmation) to mark a network Private, since Windows treats
  new Wi-Fi as Public. The passcode lives in the git-ignored `.env`.
- The CSRF origin guard and Host check stay on for phones too. The launcher restarts the server
  when `.env` changes.
- **Limit**: plain HTTP. Wi-Fi encryption keeps outsiders out; devices on the same network could
  read the traffic. Away from home would need a private network such as Tailscale (not built).

## Incognito chats (2026-11-30)

- **Owner's request**: "an option for incognito that does not save any artifacts". Owner's choices:
  the audit log keeps **the action without its content**; the chat ends **as soon as you leave it**.
- **A throwaway database, Library and workspace per chat** (`data/incognito/<random>`), so the agent
  loop, tools and image creation run unchanged and nothing reaches the real history or Library.
  Deleted on leaving the chat, on closing the window (`sendBeacon`), after 6 idle hours, when the
  server stops, and — for anything a crash left — when it starts.
- **Audit entries without content**: tool, risk, decision, outcome, duration; arguments are
  `{"incognito": true}`; no ids, results or errors. The audit log stays append-only and complete.
- **Ids start at 1,000,000,000** so an incognito chat is never confused with a saved one (e.g. would
  inherit its "Allow for this conversation" grants).
- **No `write` tools in incognito** (their purpose is saving files to your folders). Code still runs,
  in the throwaway workspace; code told to write elsewhere still asks first, as always.
- **Files are served with `Cache-Control: no-store`** so the browser keeps no copies.
- Limits: the files exist on disk while the chat is open (not in memory only); the model runtime
  (Ollama) keeps no chats but may hold the conversation in memory until it unloads the model.

## Removing things from pictures (2026-11-30)

- Found live: asked to "remove the bridge", a model analysed pixels with `run_python` until the step
  limit instead of editing. The engine itself could do it (verified first, 41 s).
- **`generate_image` gains `remove`**: models fill a named field more reliably than they follow advice.
  With `remove`, the tool (1) puts it in the negative prompt, (2) repaints fully (strength 1),
  (3) drops every phrase of the prompt that names the removed thing or says "no …" (image models act
  on every word: "no dock" paints a dock), and (4) widens the box sideways and below by a quarter
  (models draw boxes too tight; leftovers stayed at the edges) but never upward (the sky above an
  object holds things that must stay, like the moon).
- **Edits keep the reference's shape**: without a size, the nearest size to the reference's aspect is
  used, not square (which cropped landscape photos).
- **The model is told it has not seen an edit's result** and not to add links: it described results
  it could not see and invented file paths.
- **Chat shows images only from the Library** (`/api/library/<id>/file`). A model-written image link
  to the internet would make the app contact it; invented paths showed as broken images.

## Launcher restarts an outdated server (2026-11-30)

- **`/api/health` reports `started_at`**; `start.ps1` compares it with the newest modification
  time of `backend/**/*.py`, `frontend/src`, `pyproject.toml` and `uv.lock`. If the code is newer
  (or the server is too old to report it), the launcher stops that server (the process on the port
  and its uv/python launchers) and starts the current one. Reason: an icon click after an update
  reopened a server still running old code, so new endpoints returned 404/405 ("Method Not Allowed").

## Images and marketing — Poiesis (2026-12-01)

- **Owner's approval of a four-step plan**: images everywhere → local engine → image creation
  with reference images and editing → a marketing kit.
- **Local engine: OpenVINO GenAI on the Intel Arc 140V** (`openvino-genai` 2026.5 +
  `huggingface-hub` for the download). Ollama's image generation was Mac-only and has been
  withdrawn; nothing else runs on this GPU as directly. OpenVINO telemetry explicitly opted out.
- **Model: Juggernaut-XL v9, int8, pre-converted by OpenVINO (3.5 GB)** — SDXL-class (the fastest
  family on integrated graphics), photorealistic, CreativeML OpenRAIL-M (commercial use of
  outputs allowed with use-based restrictions). FLUX.1-schnell (Apache 2.0, 9 GB, slower here) kept
  as a later option.
- **Measured before building**: 512 px 9 s, 1024 px 35–47 s; a compiled-model cache cuts loading
  from 50 s to ~7 s.
- **Bugs found by measuring, worked around**: (1) the model's `trailing` timestep spacing gave pure
  noise at 12/18/22/30/35/36 steps → switched to SDXL's standard `leading` automatically, plus a
  noise check with one retry; (2) building inpainting from a shared image-to-image pipeline crashes
  natively → all three pipelines are built from the inpainting pipeline; (3) region edits re-rendered
  the whole image → the original is restored outside the edit area through a soft mask.
- **One model in memory, unloaded after 10 idle minutes**; one generation at a time; Stop works
  between steps (pipeline callback). Image generation and chat share the GPU.
- **New risk level `create`**: adds something new to the Library and can never change, delete or
  send anything — allowed by default and not escalated by the untrusted-content safeguard.
- **Words are never generated.** Image models misspell; `compose_marketing` typesets headline,
  subline and button with Pillow in the brand's fonts, with a 4.5:1 contrast fallback. The model
  is told to keep words out of image prompts.
- **Brand kit in settings** (`brand` key): colours, Windows or Library fonts, Library logo.
- **Attachments are Library items**: anything attached in chat is uploaded to the Library first
  and referenced by id. Vision-capable models (asked from Ollama, cached) receive the latest images
  (downscaled to 1024 px); every model gets a note with each attachment's id and path.
- **Images made by code are collected**: new PNG/JPG/WebP files in the workspace after
  `run_python` / `run_command` are saved to the Library and shown in the chat.
- **Schema v4** (backup first): library kinds image and font, origin + meta, message attachments.
- **SVG and GIF are refused** (SVG can carry scripts; GIF animation is out of scope).

## The Library of Alexandria (2026-12-01)

- **Owner's request: a Settings tab, "Library of Alexandria", holding everything uploaded.**
  Also reachable from a temple icon in the sidebar.
- **New dependencies, owner-approved**: pandas (analysis; models write it far more reliably than
  plain csv code), openpyxl (Excel), pypdf (PDF text), matplotlib (charts). They are in the app's
  environment, which `run_python` also uses, so model code can import them.
- **Raw-body uploads** (`POST /api/library?name=…`) streamed to disk — no multipart dependency,
  nothing large held in memory; 50 MB per file; rejected uploads leave nothing behind.
- **Stored under generated names in `data/library`**, catalogued in SQLite (schema v3, backed
  up first) with a profile: columns, types, missing values, numeric min/max/mean, sample rows,
  sheets, headings, opening text. A model can understand an item without reading all of it.
- **De-duplicated by SHA-256**: the same file uploaded twice is stored once.
- **Read-only for models**: the library folder is a read-only sandbox root — `read_file` can read
  it, `write_file` cannot touch it; `library_catalog` lists items with full paths. Its output
  counts as untrusted content (sample rows are the user's data), so running code afterwards asks.
- **CSV reading is forgiving**: the separator is sniffed (`,` `;` `|` tab) and Windows-1252 is
  tried after UTF-8 — common for Excel exports.
- **`.xls` (old Excel) is refused with a hint** to save as `.xlsx`; it would need another library.
- **matplotlib runs headless** (`MPLBACKEND=Agg`): charts are saved to files; showing images in
  the chat is not built yet.

## V2 stage 3 — tools that change things (2026-12-01)

- **Owner's decision: "Allow, with safeguards."** Code tools default to *Ask first* and may be
  set to *Allow*; nothing is sandboxed (Windows 11 Home has no Windows Sandbox; Docker/WSL would
  be a separate project). Two safeguards override *Allow*, and even "Allow for this conversation":
  1. **Destructive or risky actions** — deleting, moving, overwriting; disks, registry, shutdown,
     stopping programs; network access; starting other shells or programs; hidden or generated
     code; creating scripts; replacing an existing file.
  2. **Anything beyond reading after the model has read outside content** (prompt-injection guard).
- **Safeguards are tripwires, not a sandbox.** PowerShell is checked per pipeline segment (the
  command word, including `cmd /c …` and nested shells) plus a few anywhere-patterns (registry
  paths, encoded commands, redirection) — so `Get-Date -Format` does not look like `format`.
  Python is checked with patterns. Disguised code can get past them; the UI says so when
  switching a tool to *Allow*.
- **Code output does not count as untrusted content**; only file-reading tools do. Otherwise
  every second command would ask and *Allow* would mean little. Known gap: a command that prints
  a file's contents bypasses the prompt-injection guard. Documented, not hidden.
- **Bounded execution**: `data/workspace` as working folder, stdin closed, 60 s limit with
  process-tree kill (`taskkill /T`), 20 000-character output cap, environment scrubbed of names
  containing KEY/TOKEN/SECRET/PASSW/CREDENTIAL/AUTH/COOKIE/SESSION and `LOGOS_*` (live check:
  the owner's environment holds several API keys; none reach code The Logos runs).
- **Python runs with the app's interpreter in isolated mode** (`-I -X utf8`) from a temporary
  script file (removed afterwards); **commands use Windows PowerShell 5.1** with UTF-8 output.
- **write_file never deletes**; creates parent folders; `create` refuses to replace; resolves the
  nearest existing ancestor so junction escapes are caught for not-yet-existing paths.
- **"Allow for this conversation"** is in memory (ends with the server or when the conversation
  is deleted), only offered for ordinary rule approvals, never for safeguard approvals.
- **Code tools are told the allowed folders** — found live: a command used `./reading-list.md`,
  which points into the workspace.
- **Confirmation when switching a write/execute tool to Allow**, spelling out what it means.

## V2 stage 2 — Praxis core (2026-11-30)

- **One path for every action**: registry → validation → policy → approval → run → audit.
  Later tools (write, execute, network) plug into the same path; nothing bypasses it.
- **Read-only tools first** (`current_time`, `list_directory`, `read_file`): the machinery is
  proven before anything that can change state exists.
- **Defaults by risk**: reading inside allowed folders is allowed; write/execute/network ask.
  Per-tool overrides (allow / ask first / never); "never" tools are not offered at all.
- **No folders by default** — file tools are inert until the owner allows a folder. Whole
  drives cannot be allowed; protected files (secrets, keys, VCS, environments, databases) stay
  unreadable inside allowed folders, even with approval (verified live with a decoy `.env`).
- **Untrusted content escalates**: after a tool returns outside content, any non-read tool must
  be approved even if set to allow — a file could carry prompt-injection text.
- **Sandbox resolves before checking** (symlinks, junctions, `..`). Junctions need no special
  rights on Windows, so they are tested explicitly.
- **Audit log is append-only in the database** (triggers), records every outcome including
  blocked, denied, timed out and cancelled, and is not tied to conversation lifetime.
- **Approvals are in-memory and cancel-on-disconnect**: an approval nobody answers is a denial.
  *Deferred*: runs that survive the browser closing — not needed while cancellation is the
  safe default; revisit for long-running plans (stage 6).
- **CSRF protection by Origin / Sec-Fetch-Site** rather than tokens: browsers always send them
  on cross-site writes; any local process could call the API anyway (same user, no login).
- **Schema v2 by table rebuild with a pre-migration backup** — SQLite cannot alter a CHECK
  constraint. Rehearsed on a copy of the owner's real database before shipping: all data
  preserved, integrity ok.
- **Models are told the allowed folders** in the file tools' descriptions, and "not found"
  errors list them — found live: `qwen3:8b` otherwise guessed `notes`, then `Documents`.
- **Empty replies are explained** — found live: a model can reason, then emit a tool call
  Ollama cannot parse, leaving neither text nor a call.
- **Each model step is its own message**, so history, context and the UI all show the exchange
  as it happened; the UI shows results inside the card of the call they answer.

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
