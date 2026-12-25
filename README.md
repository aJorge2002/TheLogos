# The Logos

A private AI workspace that runs entirely on one laptop: chat with tools, knowledge search, image
generation, and agents that build a finished website from a business name.

![Web Studio showing a finished website, with a field to request a change](docs/images/web-studio.webp)

## The problem

Local models are private and free to run, but small. An 8B model on an integrated GPU invents facts,
forgets instructions, and shares its memory with everything else on the machine. The Logos is an answer to
one question: **how much dependable work can a small local model do if the system around it is built
well?**

The approach is to let the model do what it is good at (language) and give everything else to code: what
it may do, what it may claim, how much it can read at once, and what happens when it fails.

## What it does

- **Chat** with any local Ollama model: streaming, reasoning shown separately, attachments, citations from
  your own documents, and measured speed and context use under every reply.
- **Tools under control.** Files, Python, PowerShell, images, notes. Each use goes through a policy, asks
  you when it should, and lands in a log the app itself cannot edit.
- **Web Studio.** a name goes in; a design brief, checked copy, four generated photos and a one-page
  website come out. Then ask for changes in plain words.
- **Departments** that work side by side and hand work to each other, and stop where a person must decide.
- **Plans**: multi-step or scheduled work that you approve before it runs, and that resumes after a restart.
- **Library** and Obsidian notes, searched by meaning and by words together.

## How a website gets built

![The build log: a refused draft, the photos and the page checks](docs/images/build-log.webp)

The model never writes HTML. It answers in JSON, and code decides whether the answer is good enough.
Copy that claims something nobody said, or that would fit any business, is sent back with the exact
sentence. In the build above the model promised to come *"promptly"*, then fell back on *"solutions"*; both
drafts were refused and the third passed.

The page is rendered from a tested template, checked (headings, images, links, contrast, weight, no
outside requests), and only then put in place of the previous version, in one step that is undone if
anything goes wrong.

## Tools ask first

![A Python script waiting for approval in the chat](docs/images/approval.webp)

The model proposed the script; nothing runs until it is allowed. Every decision is recorded in an audit
log that the database itself refuses to change.

## Architecture

```mermaid
flowchart LR
    UI["React interface"] -->|"HTTP, NDJSON"| API["FastAPI<br/>one local process"]
    API --> AGENT["Agent loop<br/>policy, approval, audit"]
    API --> DEPT["Departments<br/>work orders"]
    DEPT --> AGENT
    AGENT --> NOUS["Providers<br/>context fitting, metrics"] --> OLLAMA["Ollama"]
    AGENT --> TOOLS["Tools, library,<br/>hybrid search"] --> DB[("SQLite<br/>and files")]
    DEPT --> IMG["Image engine<br/>OpenVINO"]
    OLLAMA --> GPU[("One shared GPU")]
    IMG --> GPU
```

Python 3.12, FastAPI, SQLite and React 19 with four runtime dependencies in the interface. No cloud
service, message queue, vector database or agent framework. Details and the data model:
[docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).

### Decisions worth asking about

| Decision | Why | What it costs |
|---|---|---|
| Content as JSON, page from a template | Markup, contrast and accessibility stop depending on the model | Every site shares three themes and one layout |
| Refuse and explain, up to three times | A small model fixes a named sentence far better than a general rule | Minutes per rewrite; sometimes a build fails and says why |
| One policy path for every model action | Nothing to audit twice, nothing that slips past | Tools need approvals that a demo would skip |
| Fit every prompt to 16K tokens | The GPU also draws the screen; a larger context makes the laptop sluggish | Long chats are condensed for the model (never for you) |
| Unload the chat model before photos | Both do not fit in shared graphics memory | A few seconds of reloading afterwards |
| SQLite and one process | One file to back up, nothing to operate | One user, one machine |

The full record, including what was tried and dropped, is in [docs/DECISIONS.md](docs/DECISIONS.md).

## Measured on the reference laptop

Intel Core Ultra 7 258V, Arc 140V integrated GPU, 32 GB of shared memory, Windows 11, Ollama 0.40.25,
`qwen3:8b` (Q4_K_M) at a 16K context. Measured on 2026-12-24 by the app itself; single runs, not averages.

| What | Measured |
|---|---|
| Writing speed | 12.5 to 12.8 tokens per second |
| First token, model in memory and the chat already read | 0.9 s |
| First token on a cold start (12.0 s of it loading the model, 2,883 tokens to read) | 28.6 s |
| Model in memory | 6.4 GB, all of it on the GPU |
| A website from a name, two builds | 13 min 5 s and 14 min 51 s |
| of which: writing the copy (three drafts) | 8 min 27 s |
| of which: four photos | 5 min 18 s |
| A change in wording, all photos kept | 3 min 37 s |
| A change to one photo | 3 min 18 s, including a server killed and restarted halfway |


You can reproduce the chat figures by opening the time under any reply, and the build figures in any build
log. The numbers come from Ollama's counters and a monotonic clock
([metrics.py](backend/nous/metrics.py)); what is not reported is not shown.

![A chat with the measurements of a reply and the runtime panel open](docs/images/chat.webp)

## Privacy

- The server listens on `127.0.0.1` only, refuses other `Host` names and requests from other websites.
- Nothing leaves the computer unless you configure an external provider yourself; the interface marks such
  models. The interface loads no outside fonts, scripts or images.
- Keys live in `.env` and are never stored in the database or returned by the API.
- An incognito chat lives in a throwaway database that is deleted when you leave it.
- Optional phone access works on the home network, behind a passcode.

## Install and run

You need Windows 11, [uv](https://docs.astral.sh/uv/), Node.js 20 or newer, and
[Ollama](https://ollama.com) with a model:

```powershell
ollama pull qwen3:8b
```

```powershell
ollama pull qwen3-embedding:0.6b
```

```powershell
powershell -ExecutionPolicy Bypass -File .\start.ps1
```

The script installs dependencies on first run, builds the interface, starts the server at
<http://127.0.0.1:8000> and opens it. `install-shortcuts.ps1` adds a desktop icon.

`qwen3-embedding` is needed for knowledge search only. Image generation needs an OpenVINO model in
`data\models` (Z-Image Turbo, 9.6 GB); without one everything else works and websites are built without
photos.

On other systems, start it by hand: `uv sync`, then `npm ci` and `npm run build` in `frontend/`, then
`uv run python -m backend.main`. Only Windows is tested. For hot reload run `npm run dev` in `frontend/`.

### Configuration

All settings are optional. Copy `.env.example` to `.env` and uncomment what you need.

| Variable | Default | Purpose |
|---|---|---|
| `LOGOS_HOST` / `LOGOS_PORT` | `127.0.0.1` / `8000` | Server address. Keep the host local: there is no authentication. |
| `LOGOS_DATA_DIR` | `./data` | The database, library and models |
| `LOGOS_SITES_DIR` | `Documents\Logos Websites` | Where Web Studio saves websites |
| `LOGOS_EDGE_PATH` | *(found automatically)* | Microsoft Edge, for website previews |
| `OLLAMA_URL` | `http://127.0.0.1:11434` | Ollama |
| `LOGOS_REQUEST_TIMEOUT` | `300` | Seconds to wait on a model, including loading |
| `LOGOS_KEEP_ALIVE` | `30m` | How long Ollama keeps the chat model in memory after a reply (`-1`: always) |
| `LOGOS_PRELOAD` | `1` | Load the chat model when the chat opens; `0` waits for the first message |
| `LOGOS_MAX_STEPS` / `LOGOS_MAX_REPLY_SECONDS` | `32` / `900` | How much work one reply may take before it is answered with what was found |
| `LOGOS_IMAGE_MODEL` / `LOGOS_IMAGE_EDIT_MODEL` | Z-Image Turbo / Juggernaut-XL v9 | Folders in `data\models` |
| `LOGOS_EMBED_MODEL` | `qwen3-embedding:0.6b` | Embeddings for knowledge search |
| `LOGOS_OPENAI_BASE_URL`, `_API_KEY`, `_LABEL` | *(unset)* | An OpenAI-compatible provider, such as LM Studio. A non-local address sends that provider's chats to it. |

## Tests

```powershell
.\test.ps1
```

675 backend tests (two more are skipped: one needs the GPU, one needs a Windows setting) and 130 interface
tests. They use a fake provider and temporary folders: never your data, your models or the network. The
real image model has its own opt-in test (`LOGOS_TEST_GPU=1`).

## Limits

- An 8B model still writes plain copy, and a build can fail its checks four times. It then says so, keeps
  what was finished, and can be tried again.
- Generated photos can show garbled small text or odd tools. Look before you publish.
- Code the model runs is **not sandboxed**. Safeguards catch the usual dangerous actions, not all of them;
  approvals are the real protection.
- One generation at a time in the chat. Departments and plans wait while a chat is answered, unless they are
  already writing their own answer; then both are slower until it is finished.
- Websites are one page with three themes. There is no hosting, CMS or form handling, by design.
- It is built for one person on one Windows computer.

## Documentation

[User guide](docs/GUIDE.md) · [Architecture](docs/ARCHITECTURE.md) · [Decisions](docs/DECISIONS.md) ·
[Demo script](docs/DEMO.md) · [Refinement report](docs/REFINEMENT.md) · [Progress](docs/PROGRESS.md) · [Roadmap](docs/ROADMAP.md)
