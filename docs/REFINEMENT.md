# Refinement report, 2026-12-24

The aim was one coherent, demonstrable product out of what already existed: no new sections, agents, model
providers or dependencies.

## 1. What the audit found

Baseline: 544 backend and 91 interface tests passing. The engineering underneath was sound (policy, approval
and audit for every action, resumable work, context fitting). The problems were elsewhere.

| Finding | Evidence |
|---|---|
| A rebuild took the live site down first | The old page was archived before ten minutes of work; one real site had no page |
| Revisions existed in the backend but nobody could ask for one | `revise_site` had no button or endpoint, and rewrote everything |
| Chat history was unusable | 81 of 83 "chats" were internal department transcripts |
| Runtime measurements were thrown away | Ollama's counters reached the browser and were ignored |
| The interface promised "3–5 minutes" per site | Uninterrupted builds in the database took 5 to 12 |
| The flagship was two levels deep, with one line of status | "Writing the copy", for eight minutes |
| Generated pages were blank below the top until scrolled | Also in print and full-page captures |
| "Done today" counted yesterday evening | Local date compared with UTC |
| The README described the first version only | "A polished chat application" |

## 2. What changed

**Interface.** A design system in which each colour means one state; five workspaces with addresses;
a runtime line in the sidebar; model details in the menu; speed, time and context per reply; code
highlighting; chats grouped by day; consistent loading, empty and failure states; an error in one workspace
no longer blanks the app.

**Web Studio.** A brief with everything the owner knows; a build log with each phase's output, real
durations and every refused draft; the live page at desktop and phone width; change requests in plain
words; files and earlier versions; nine checks on each finished page.

**Reliability.** Sites are built aside and swapped in; the swap resumes after a power cut and is undone if a
file is locked; an old order cannot replace newer work; schema v11 with an automatic backup.

## 3. Decisions

In [DECISIONS.md](DECISIONS.md), first section, with reasons and costs.

## 4. Before and after

| Before | After |
|---|---|
| ![](images/before/web-studio-building.webp) | ![](images/build-log.webp) |
| ![](images/before/web-studio.webp) | ![](images/web-studio.webp) |
| ![](images/before/chat.webp) | ![](images/chat.webp) |
| ![](images/before/business.webp) | ![](images/business.webp) |

## 5. Verification

- **Automated**: 586 backend tests pass (2 skipped, as before) and 124 interface tests. New ones cover the
  swap cut off at every move, locked files, retries, revisions, migration, routing and measurements.
- **Live, with real models on fictional businesses**: a site built from the brief form (two drafts refused);
  a wording change (one of 15 fields changed, all photos kept); a photo change with **the server killed during
  the photo**, which resumed there without rewriting the copy; a tool approval and the code run after it;
  Stop; an incognito chat (nothing left on disk); the server and Ollama unreachable.
- **Measurements** shown in the interface were compared with Ollama's raw counters: identical.
- **Migration** run on a temporary copy of the real database: every row identical, 2 chats shown, 81
  transcripts filed. The real database was not opened by the new version.
- **Layouts** at 390, 820 and 1440 px, with no sideways scrolling. **Lighthouse**: 100 for accessibility,
  best practices and SEO on a generated page (mobile) and on Web Studio and Prospects (desktop).
- **Review** of the finished change found 13 problems in this change, among them an endless request
  loop on reloading a chat. All were fixed, most with a test that reproduces them.

## 6. Performance

- A wording change takes 3 min 37 s. It could not be requested before; a full rebuild took 13 to 15 minutes.
- The main script went from 543 KB to about 460 KB; other workspaces load on use.
- Model speed did not change and was not a goal: about 12.7 tokens per second.

## 7. What remains

- Copywriting is the slow part (up to four attempts of two to three minutes each).
- Not exercised live in this pass: plans on a schedule, phone access, brand images, Obsidian. Their tests pass
  and their code changed little or not at all.
- Lighthouse was not run on every workspace, and not on real phones.
- See also *Limits* in the [README](../README.md#limits).

## 8. Changed files

- **Backend** (18): `agora/company.py`, `agora/departments.py`, `agora/orders.py`, `agora/sitebuilder.py`, `agora/tools.py`, `agora/webstudio.py`, `api/company.py`, `api/conversations.py`, `api/system.py`, `mnemosyne/store.py`, `nous/ollama.py`, `praxis/agent.py`, `praxis/builtin.py`, `praxis/files.py`, `schemas.py`, `agora/sitecheck.py` (new), `hardware.py` (new), `nous/metrics.py` (new)
- **Backend tests** (5): `test_company.py`, `test_library.py`, `test_mnemosyne.py`, `test_runtime.py` (new), `test_web_studio_versions.py` (new)
- **Documentation** (9): `AGENTS.md`, `README.md`, `docs/ARCHITECTURE.md`, `docs/DECISIONS.md`, `docs/PROGRESS.md`, `docs/ROADMAP.md`, `docs/DEMO.md` (new), `docs/GUIDE.md` (new), `docs/REFINEMENT.md` (new)
- **Interface** (37): `App.tsx`, `api/client.ts`, `api/types.ts`, `components/Attachments.tsx`, `components/BrandPanel.tsx`, `components/Business.tsx`, `components/ChatView.tsx`, `components/Company.tsx`, `components/Composer.tsx`, `components/Dialog.tsx`, `components/KnowledgePanel.tsx`, `components/LibraryPanel.tsx`, `components/Markdown.tsx`, `components/MessageItem.tsx`, `components/ModelSelector.tsx`, `components/PlansDialog.tsx` (removed), `components/PraxisSettings.tsx`, `components/SettingsDialog.tsx`, `components/Sidebar.tsx`, `components/ToolCallCard.tsx`, `components/icons.tsx`, `hooks/useChat.ts`, `index.css`, `lib/format.ts`, `components/Plans.tsx` (new), `components/ReplyMetrics.tsx` (new), `components/RuntimePanel.tsx` (new), `components/studio/BriefForm.tsx` (new), `components/studio/BuildLog.tsx` (new), `components/studio/SitePreview.tsx` (new), `components/studio/Studio.tsx` (new), `components/studio/projects.ts` (new), `components/ui.tsx` (new), `hooks/usePolling.ts` (new), `hooks/useRuntime.ts` (new), `lib/highlight.ts` (new), `lib/route.ts` (new)
- **Interface tests** (9): `components/business.test.tsx`, `components/company.test.tsx`, `components/images.test.tsx`, `components/library.test.tsx`, `components/plans.test.tsx`, `components/tools.test.tsx`, `App.test.tsx` (new), `components/shell.test.tsx` (new), `components/studio/studio.test.tsx` (new)

## 9. Screenshots

`docs/images/`: `web-studio`, `build-log`, `chat`, `approval`, `business`, `phone`. All show fictional
businesses and real output.

## 10. Demonstration

[DEMO.md](DEMO.md): 90 seconds, with what to prepare.
