# User guide

How to use The Logos day to day. For what it is and how it is built, see the [README](../README.md).

## Starting and stopping

**Desktop icon.** Run this once to create *The Logos* on the Desktop and in the Start menu:

```powershell
powershell -ExecutionPolicy Bypass -File .\install-shortcuts.ps1
```

The icon plays the opening sequence while the server starts in a minimized window titled *The Logos
server*, then opens The Logos in its own app window (Microsoft Edge app mode). Click the splash or press
any key to skip it. If The Logos was updated since its server started, the icon restarts the server
first. Closing the app window leaves the server running; close *The Logos server* window to stop it.
Remove the icons with `.\install-shortcuts.ps1 -Remove`.

**Terminal.** Double-click `start.cmd`, or run `powershell -ExecutionPolicy Bypass -File .\start.ps1`.
It installs dependencies on first run, rebuilds the interface when its sources change, checks Ollama,
starts the server at <http://127.0.0.1:8000> and opens your browser. Options: `-NoBrowser`, `-Rebuild`,
`-AppWindow`, `-Splash`.

**Updates.** On first start after an update The Logos upgrades its database and keeps a copy of the
previous one as `data\logos.v<N>-backup.db`.

## Finding your way

The sidebar has five workspaces: **Chat**, **Web Studio**, **Business**, **Plans** and **Library**.
Each has its own address (for example `#/studio/7`), so reload, Back and bookmarks work. An amber
number is something waiting for you; a bronze dot means the machine is working.

The line at the bottom of the sidebar says what the computer is doing for The Logos right now. Open it
for the model in memory, its size, whether it runs on the GPU, its context size, and memory in use.

## Chat

- Choose the model at the top right. The menu shows each model's size and which one is in memory
  already (that one answers without a loading wait).
- **Esc** or **Stop** ends a reply; the text so far is kept. **Ask again** repeats the last question.
- Under each reply are its total time and writing speed. Click them for time to first token, tokens
  read and written, and how full the context is.
- While a reply runs, the line under the message box says what is happening (loading the model, thinking,
  the tool in use, waiting for your approval, writing), for how long, and at which step.
- If looking further brings nothing new, or a reply uses up its steps, The Logos answers with what it found
  and says so. Send “continue” for more.
- **Settings, Preferences, Reasoning before the answer**: *Automatic* answers simple messages straight away
  and lets the model reason about longer ones and problems to work out. *Always* is slower and sometimes better.
- When a chat outgrows the model's context, older messages are condensed into a summary for the model.
  Everything stays visible to you; *Show summary* shows what the model was given.
- Attach images or files with the paperclip or by dropping them in. They are saved to the Library.

**Incognito chat** (the mask beside *New chat*) keeps nothing: no history, no attachments, no generated
images. It is deleted when you leave it, close the window or stop The Logos. Tools that save files to
your folders are off. The audit log notes only that an action happened, never what it was about.

## Web Studio

Type a business name and press **Build website**. Everything else is optional: trade, town, phone,
email, colours, voice, and **facts the page may state**. The copy may claim nothing beyond those facts.

The **build log** shows each phase with what it produced and how long it took: the trade it understood,
the design it chose, the copy (and why any draft was refused), the photos as they are made, and the
checks on the finished page.

The finished site is shown live at desktop or phone width. Then:

- **Request a change** in plain words: *"Mention stump grinding in the headline"*, *"Make the buttons
  navy"*, *"Use a photo of a copper pipe repair"*. The rest of the page stays as it is, and photos are
  only made again when the request is about them.
- **Rebuild** starts again from the brief.
- **Files** lists what was written, opens the folder, and links to earlier versions.

The website that is live stays in place until a new version is finished; a failed or cancelled build
changes nothing. Unknown phone, email or address appear on the page as yellow `[Add …]` placeholders.

Sites are saved in `Documents\Logos Websites\<business>\`: `index.html`, `images\`, previews,
`site.json` (how it was made) and `README.txt` (how to publish it). To put one online, upload
`index.html` and `images\` to any static host.

## Business

The agency works as four departments that run side by side and hand work to each other. The **Floor**
shows them live.

- **Web Studio** builds the site.
- **Outreach** then drafts a short email. Edit it, **Approve**, copy it into your mail with the preview
  attached, send it yourself, and **Mark sent**. The Logos never sends email.
- **Sales** qualifies businesses, asks you for missing contact details, and has Outreach draft a
  follow-up on its date.
- **Director** opens work for the others when you ask in a chat, for example *"Build sites for every
  found prospect without a website"*.

**Prospects**: add one, import a CSV, or paste a list (a Markdown table or spreadsheet rows). The
Logos does not search the web. Check pasted lists: an assistant that made one can be wrong about who
has no website.

**Settings** (in Business) holds your name, agency, postal address (required in commercial email),
offer, follow-up delay, automatic hand-off per department, and a model per department.

## Plans

Ask in a chat for work with several steps or on a schedule. The Logos proposes a plan; nothing runs
until you approve it in **Plans**. Each step follows the same tool permissions as a chat, and an
interrupted plan continues at the step it had reached. Scheduled plans run while The Logos is open.

## Library and knowledge

The Library keeps CSV, TSV, Excel, JSON, PDF, Markdown, text, images and fonts, up to 50 MB each. The
Logos can read them but never changes or deletes them. **Settings, Knowledge** adds Obsidian vaults and
memories. Replies that used a document or note cite it.

## Images and marketing

- *"Create a photo of…"*, *"make a moodier version of this"* (with an image attached), *"replace the
  top-left corner with…"*.
- Set your brand once in **Settings, Brand**, then ask *"Make an Instagram post for… with the headline
  …"*. The picture is generated; your exact words are typeset, so they are never misspelled.
- Two image models live in `data\models`: Z-Image Turbo (Apache 2.0) creates images, Juggernaut-XL v9
  (CreativeML OpenRAIL-M) edits regions. One is in memory at a time.

## Tools and permissions

In **Settings, Tool permissions**: turn tools on or off, list the folders file tools may see, and set
each tool to *Allow*, *Ask first* or *Never*. Writing files and running code ask first by default, and
unanswered requests are denied after 10 minutes.

**Safeguards** ask even for allowed tools: deleting, moving or overwriting files, disks, the registry,
stopping programs, network access, starting other programs, hidden or generated code, and anything
beyond reading after the model has read a file. They catch the usual ways of doing these things, not
every way. Code is **not sandboxed**: it runs with your permissions in `data\workspace`, for at most 60
seconds, without your API keys. **Tool activity** lists every action; it cannot be edited or deleted.

## On your phone (same Wi-Fi)

Run `.\phone-access.ps1` once. It creates a passcode, allows The Logos through the Windows Firewall on
private networks only (asks for administrator approval) and shows the address to open. Restart The Logos,
then scan the code in **Settings, System, Phone** with the phone's camera (it works once, for 5
minutes), or type the passcode. Five wrong passcodes lock a device out for 15 minutes. Use it only on a
home Wi-Fi you trust: the connection is plain HTTP. `-Off` turns it off, `-NewPasscode` signs every
device out.
