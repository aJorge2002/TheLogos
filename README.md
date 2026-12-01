# The Logos

*Reason. Wisdom. Action.*

The Logos is a private, local-first personal AI hub. V1 is a polished chat application for
models running on your own computer through [Ollama](https://ollama.com), with persistent
conversation memory. Nothing leaves your machine unless you explicitly configure an external
provider.

## Features (V1)

- Streaming chat with any local Ollama model, with a model selector
- Stop generation at any moment (the partial reply is kept)
- Reasoning models: thinking is shown separately in a collapsible panel
- Persistent conversation history (SQLite) — create, reopen, rename, delete
- Markdown rendering with code blocks and one-click copy
- Settings: default model, system prompt, history window, context window, temperature
- System status: backend, Ollama connectivity, models, active model, storage
- **Tools, under your control**: The Logos can check the time, read and write text files in
  folders you allow, and run Python or PowerShell — each use follows your rules, asks first
  when you want it to, and is recorded in an activity log (Settings → Permissions / Activity)
- Responsive layout for desktop and narrow windows
- An opening sequence on launch — click or press any key to skip; it is not shown if
  Windows is set to reduce animations

## Requirements

- Windows 11 (other platforms work with the manual commands below)
- [uv](https://docs.astral.sh/uv/) (installs Python 3.12 automatically)
- Node.js 20+ (only needed to build the interface)
- Ollama, running, with at least one model pulled (e.g. `ollama pull qwen3:8b`)

## Start

### Desktop icon (recommended)

Create a **The Logos** icon on the Desktop and in the Start menu (once):

```powershell
powershell -ExecutionPolicy Bypass -File .\install-shortcuts.ps1
```

The icon plays the opening sequence directly on your desktop (a frameless splash, drawn
natively by `assets\splash.ps1`) while the server starts in a minimized window titled
*The Logos server*; as the splash fades, The Logos opens in its own app window (Microsoft
Edge app mode: no tabs or address bar). Click the splash or press any key to dismiss it.
If The Logos is already running, the icon plays the splash and opens the window again; if The Logos was
updated since that server started, the icon restarts the server first. To stop The Logos, close the
*The Logos server* window; closing the app window alone leaves the server running.

To pin it to the taskbar: right-click the desktop icon → **Show more options** → **Pin to taskbar**.
Remove the icons with `.\install-shortcuts.ps1 -Remove`. The icon is drawn by
`assets\make-icon.ps1` into `assets\logos.ico`.

### From a terminal

Double-click **`start.cmd`**, or from PowerShell in the project folder:

```powershell
powershell -ExecutionPolicy Bypass -File .\start.ps1
```

The script installs dependencies on first run, rebuilds the interface when its sources
change, checks Ollama, starts the server at <http://127.0.0.1:8000> and opens your browser.
Close the window (or press Ctrl+C) to stop. Options: `-NoBrowser`, `-Rebuild`, `-AppWindow`,
`-Splash` (desktop opening sequence).

Your conversations are stored in `data\logos.db` and survive restarts.

### Manual start

```powershell
uv sync
cd frontend; npm ci; npm run build; cd ..
uv run python -m backend.main
```

### Development (hot reload)

Run the backend as above, then in `frontend/`: `npm run dev` and open <http://127.0.0.1:5173>
(API calls are proxied to port 8000).

## Configuration

Copy `.env.example` to `.env` and uncomment what you need. All settings are optional.

| Variable | Default | Purpose |
|---|---|---|
| `LOGOS_HOST` / `LOGOS_PORT` | `127.0.0.1` / `8000` | Server address. Keep the host local: there is no authentication. |
| `LOGOS_DATA_DIR` | `./data` | Where the SQLite database lives |
| `OLLAMA_URL` | `http://127.0.0.1:11434` | Ollama endpoint |
| `LOGOS_REQUEST_TIMEOUT` | `300` | Seconds to wait on a model (covers load time) |
| `LOGOS_OPENAI_BASE_URL` | *(unset)* | Enables an OpenAI-compatible provider (LM Studio, llama.cpp, vLLM, or a cloud API) |
| `LOGOS_OPENAI_API_KEY` | *(unset)* | API key for that provider |
| `LOGOS_OPENAI_LABEL` | `OpenAI-compatible` | Display name for that provider |
| `LOGOS_SITES_DIR` | `Documents\Logos Websites` | Where Web Studio saves the websites it builds |
| `LOGOS_EDGE_PATH` | *(found automatically)* | Microsoft Edge, used for site preview screenshots |

A non-local `LOGOS_OPENAI_BASE_URL` sends the messages of conversations using that provider's
models to that service. The interface marks such models and providers as *external*.

Preferences (default model, system prompt, context sizes, temperature) are edited in the
app under **Settings** and stored in SQLite.

### On your phone (same Wi-Fi)

Run `.\phone-access.ps1` once: it creates a passcode, allows The Logos through the Windows
Firewall on **private (home) networks only** (asks for administrator approval), and shows the
address to open on your phone, e.g. `http://192.168.1.24:8000`. Click The Logos icon to restart
it. Easiest: on this PC open **Settings → System status → Phone → Show QR code** and scan it
with the phone's camera. The phone opens The Logos already signed in (the code works once, for
5 minutes). Otherwise the phone asks for the passcode once and remembers it for 30 days; this PC
never needs it.
Five wrong passcodes lock a device out for 15 minutes. The PC must be on and The Logos running.
Use it only on a home Wi-Fi you trust (the connection is plain HTTP). `.\phone-access.ps1 -Off`
turns it off; `-NewPasscode` signs every device out.

### Incognito chats

**Incognito chat** (under *New conversation*) keeps nothing: no history, no attachments, no
generated images. It is deleted when you leave it, close the window or stop The Logos. Tools that
save files to your folders are off. The audit log notes only that an action happened (which tool,
allowed or not), never what it was about.

### Business: your agency's departments

Open **Business** in the sidebar. The agency works as four departments that run side by side and
hand work to each other — and stop wherever you must approve something:

- **Web Studio** — type a business name, press **Build**. It works out the trade, picks a design
  (from the design lectures and reference screenshots in your Library), writes honest copy, makes
  four photos on the GPU and builds a one-page site with desktop and phone previews — about 3–5
  minutes. Sites are saved in `Documents\Logos Websites\<business>\` (`index.html`, `images\`,
  `preview.png`, `site.json`, `README.txt` on how to publish); rebuilding keeps the old version.
  It never invents facts: unknown phone, email or address show as yellow `[Add …]` placeholders.
- **Outreach** — then drafts a short email in your own style with your offer and the legal footer.
  Edit it, **Approve**, **Copy** it into your mail, attach the preview, send it yourself, and
  **Mark sent**: the business becomes *Contacted* and the follow-up is scheduled.
  The Logos never sends email.
- **Sales** — qualifies businesses, asks you for missing contact details, and on the follow-up
  date has Outreach draft a follow-up if they have not replied.
- **Director** — opens work for the others when you ask in a chat, e.g. *"Build sites for every
  found prospect without a website"*, and reports in the daily briefing.

**Getting businesses in.** The Logos does not search the web. Paste a list — for example a table
ChatGPT made for you, or rows from a spreadsheet — into **Prospects → Paste a list** (or into a
chat: *"build sites for these"*), or import a CSV. Then **Build sites for these**. Check such lists:
a search assistant can be wrong about who has no website.

**Make each site theirs.** On a business in Prospects, fill in **Colours** (*"blue and orange like
their vans"*), **Personality** (*"family-owned, friendly"*) and **Facts their website may state**
(*"Serving Jupiter since 1990"*) before building — or tell the chat. Web Studio uses their colours,
writes in that voice and may state those facts, and still never invents others.

The **Floor** shows the whole company live (what each department is doing, handoffs, failures with
**Retry**, everything waiting for you). **Prospects** has *Build site* / *Draft outreach* per
business and for a selection. **Settings** (in Business) holds your name, agency, postal address
(required in commercial email), offer, follow-up delay, auto-handoff switches and a model per
department (default `qwen3:8b`; `gpt-oss:20b` writes better copy, slower).

### Images and marketing

- **Attach images** (paperclip or drag-and-drop) to any message — they are saved to the Library.
  Models that can see images (`logos-engineer`, `mimo-v2.6`) look at them; others use them as references.
- **Create images on this computer**: *"Create a photo of…"*, *"make a moodier version of this"*
  (with an attached image), *"replace the top-left corner with…"*. About 40 seconds each on the
  Intel Arc GPU (quality *high*: about 1.5 minutes, 1280 px, more detail); every image is saved to the Library with its prompt and settings.
- **Finished marketing images**: set your brand once in **Settings → Brand** (colours, fonts,
  logo), then ask *"Make an Instagram post for… with the headline …"*. The picture is generated,
  then your exact words are typeset in your fonts — never misspelled. Sizes: Instagram post,
  portrait and story, Facebook, LinkedIn, X, YouTube thumbnail, web banner.
- Two image models live in `data\models`: **Z-Image Turbo** (8-bit, 9.6 GB, Apache 2.0) creates images
  and variations; **Juggernaut-XL v9** (3.5 GB, CreativeML OpenRAIL-M) edits regions. Both licences
  allow commercial use of the images (Juggernaut's with use-based restrictions). One is in memory at
  a time.

### The Library of Alexandria

Open **Settings → Library of Alexandria** (or the temple icon in the sidebar) to keep documents
and data sets in The Logos: CSV, TSV, Excel (.xlsx), JSON, PDF, Markdown and text, up to 50 MB
each. Each item shows its columns, types, statistics and first rows, or its pages, headings and
opening text. Ask about them in any conversation — *"What is in my library?"*, *"Analyse
sales.csv from my library"*. The Logos can read library files but never changes or deletes them;
they are stored in `data\library`.

### Tools and permissions

Open **Settings → Permissions**:

- **Let The Logos use tools** turns all tools on or off.
- **Allowed folders**: file tools can only see inside folders you add here (full paths). Secrets
  (`.env`, keys), version control, environments and databases stay hidden even inside them.
- **Tools**: each tool's rule — *Allow*, *Ask first* (an approval card appears in the chat
  with **Allow once**, **Allow for this conversation** or **Deny**), or *Never*. Unanswered
  requests are denied after 10 minutes. Writing files and running code default to *Ask first*.

**Safeguards** ask even for tools set to *Allow*: deleting, moving or overwriting files, disks,
the registry, shutting down, stopping programs, network access, starting other programs or
shells, hidden or generated code — and anything beyond reading after the model has read a file.
They catch the usual ways of doing these things, not every way: code is **not sandboxed** and
runs with your permissions, in `data\workspace`, for at most 60 seconds, without your API keys.

**Settings → Activity** lists every tool action and decision; the log cannot be edited or deleted.
After the model reads a file, any tool beyond reading always asks first.

On first start after updating, The Logos upgrades its database and keeps a copy of the
previous one as `data\logos.v1-backup.db`.

## Tests

```powershell
.\test.ps1
```

Runs the backend suite (pytest) and the frontend typecheck and suite (vitest).

## Documentation

- [Architecture](docs/ARCHITECTURE.md)
- [Roadmap](docs/ROADMAP.md)
- [Progress](docs/PROGRESS.md)
- [Decisions](docs/DECISIONS.md)
- [Contributor conventions](AGENTS.md)
