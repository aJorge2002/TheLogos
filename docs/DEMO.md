# A 90-second demonstration

It shows one idea: a small model on a laptop does dependable work when the system around it checks what
it says. A site build takes around ten minutes on the reference laptop, so **start a build before you
begin** and have one finished site ready.

**Before you start**
1. Start The Logos with a separate data folder (`LOGOS_DATA_DIR`, `LOGOS_SITES_DIR` in the environment),
   so no real business or chat is on screen.
2. Build one site. Then start a second one, and begin when its build log shows a refused draft or photos.
3. Ask one question in a chat, so the model is in memory.

| Time | Show | Say |
|---|---|---|
| 0–10 s | **Chat.** Open the line at the bottom of the sidebar. | "Everything runs on this laptop. This is the model in memory, how much of it is on the GPU, and its context." |
| 10–25 s | Ask a short question. When it ends, open the time under the reply. | "These are Ollama's own counters and a clock, stored with the message. Nothing here is estimated." |
| 25–50 s | **Web Studio**, the running build. Open the refused draft. | "The model writes copy as JSON. Code checks it. It claimed something nobody told it, so the draft was sent back with the exact sentence." |
| 50–60 s | The photos and the page checks in a finished build log. | "Photos are made on the same GPU, so the chat model is unloaded first. Then the page itself is checked." |
| 60–75 s | **Website**: switch desktop to phone. Type a change and send it. | "I ask for a change in words. Only that changes, and the live site stays up until the new version is done." |
| 75–90 s | **Settings, Tool permissions**, then **Tool activity**. | "Anything a model does goes through one path: policy, approval, audit. The log cannot be edited, even by the app." |

**If someone asks for depth**
- *What if it crashes mid-build?* Every finished phase is stored; stop the server during the photos and
  start it again. ([webstudio.py](../backend/agora/webstudio.py))
- *How does it fit long chats into 16K tokens?* [context.py](../backend/nous/context.py) and
  [compaction.py](../backend/nous/compaction.py).
- *Why not a bigger model?* [Measurements](../README.md#measured-on-the-reference-laptop) and
  [Decisions](DECISIONS.md).
