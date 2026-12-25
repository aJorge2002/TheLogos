"""Benchmark the chat pipeline end to end: ``uv run python -m backend.bench``.

    uv run python -m backend.bench                         scripted models: counts, no GPU, seconds
    uv run python -m backend.bench --real                  the real Ollama chat model (uses the GPU for minutes)
    uv run python -m backend.bench --speed qwen3:8b,logos-engineer   raw model speeds (GPU, about a minute each)
    uv run python -m backend.bench --real --only greeting,memory --model qwen3:8b --out result.json

Everything runs on invented data in a temporary folder: never the owner's database, notes or
websites. The departments are not started, so work handed to them stays queued, and code the model
asks to run is always denied. Times are measured here; token counts and speeds are Ollama's own.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import statistics
import tempfile
import time
from pathlib import Path
from typing import Any, AsyncIterator

from backend.api.chat import begin_turn
from backend.app import create_app
from backend.config import AppConfig
from backend.nous import GenerationOptions, ModelInfo, OllamaProvider, ProviderRegistry, StreamEvent, ToolCall
from backend.nous import ollama as ollama_module
from backend.praxis import Permissions, save_permissions

DEFAULT_MODEL = "logos-engineer:latest"
NUM_CTX = 16384
TURN_LIMIT_S = 300

NOTES = {
    "Projects/Oven replacement.md": "The deck oven is a Forni M-200. Warranty number FM-88213, valid until 14 March 2028. Installer: Tomas Reyes, visits on Mondays.",
    "Projects/Website.md": "Harbor Lane needs a one-page site with opening hours, the weekly menu and a map. Budget: 900 euros. Photos by Lena, due in May.",
    "Projects/Farmers market.md": "Stall 14 on Saturdays from April to October. Fee is 35 euros a day. Bring the small card reader and two folding tables.",
    "Projects/Catering.md": "Corporate breakfasts from 12 people. Price per head 11.50 euros. Two clients so far: Nordlicht Studio and the harbour office.",
    "Business/Suppliers.md": "Flour: Mill & Sons, delivered every Tuesday at 6:00. Butter: Alder Dairy, delivered Thursdays. Order before noon the day before.",
    "Business/Prices.md": "Sourdough 4.80, rye 5.20, croissant 2.40, cinnamon roll 2.90. Last raised in January. Next review in September.",
    "Business/Staff.md": "Mara bakes nights Tuesday to Saturday. Jonas runs the counter. Holidays need three weeks of notice.",
    "Business/Hours.md": "Open Tuesday to Saturday 7:00 to 15:00, Sunday 8:00 to 12:00. Closed on Mondays.",
    "Ideas/Subscriptions.md": "A weekly bread box: two loaves for 9 euros, collected on Fridays. Start with twenty regulars before advertising it.",
    "Ideas/Classes.md": "Sourdough class for eight people on the first Monday of the month. 65 euros each, starter to take home.",
}
FILLER = (
    "\n\nBackground: this note is reviewed at the end of every month. Open points are moved to the weekly list, and "
    "finished ones are struck through but kept so that decisions can be traced later. "
)

SCENARIOS: dict[str, list[str]] = {
    "greeting": ["hi"],
    "factual": ["What is the capital of Australia, and why was it chosen?"],
    "conversation": [
        "I want to get better at waking up early. Any advice?",
        "I usually go to bed around midnight. What should I change first?",
        "Give me that as three short bullet points.",
    ],
    "memory": ["When does our flour get delivered, and from whom?"],
    "file_search": ["Look in my allowed folder: which file mentions the oven warranty, and until when is it valid?"],
    "research": ["Read every note in my Obsidian vault, one by one, then give me one line about each."],
    "business": ["Build a website for Juniper & Rye, a bakery in Bristol. Phone 0117 496 0000, family-owned, warm colours."],
    "tool_failure": ["Read the file budget-2031.txt in my allowed folder and tell me the total."],
}
SCRIPTED = {"greeting", "tool_failure", "repeating_loop", "exhausted_budget", "failed_final_answer", "research"}


class Recorder:
    """Every model call of a run: what was sent, and what the provider reported."""

    def __init__(self) -> None:
        self.calls: list[dict[str, Any]] = []

    async def relay(self, stream: Any, messages: list[Any], tools: Any, options: GenerationOptions) -> AsyncIterator[StreamEvent]:
        call: dict[str, Any] = {
            "messages": len(messages), "tools": len(tools or []), "think": options.think, "num_ctx": options.num_ctx,
            "prompt_chars": sum(len(m.content) for m in messages) + (len(json.dumps([t.as_dict() for t in tools])) if tools else 0),
        }
        self.calls.append(call)
        started = time.monotonic()
        try:
            async for event in stream:
                call.setdefault("first_token_ms", round((time.monotonic() - started) * 1000))
                if event.type == "done":
                    call.update(event.stats or {})
                yield event
        finally:
            call["duration_ms"] = round((time.monotonic() - started) * 1000)
            await stream.aclose()


class RecordingOllama(OllamaProvider):
    def __init__(self, *args: Any, recorder: Recorder, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self.recorder = recorder

    async def stream_chat(self, model, messages, options, tools=None):  # type: ignore[override]
        relay = self.recorder.relay(super().stream_chat(model, messages, options, tools=tools), messages, tools, options)
        try:
            async for event in relay:
                yield event
        finally:
            await relay.aclose()


class ScriptedModel:
    """A model with one fixed habit, for the cases a real model only shows now and then."""

    kind, id, label, base_url, local = "fake", "ollama", "Scripted", "http://127.0.0.1", True

    def __init__(self, recorder: Recorder, folder: Path) -> None:
        self.recorder, self.folder, self.habit, self.step = recorder, folder, "greeting", 0

    async def list_models(self):
        return [ModelInfo("scripted", self.id)]

    async def capabilities(self, model):
        return {"tools"}

    async def context_length(self, model):
        return NUM_CTX

    async def stream_chat(self, model, messages, options, tools=None):
        relay = self.recorder.relay(self._play(messages, tools), messages, tools, options)
        try:
            async for event in relay:
                yield event
        finally:
            await relay.aclose()

    async def _play(self, messages, tools):
        from backend.nous import ProviderError

        self.step += 1
        notes = sorted(NOTES)
        call = {
            "repeating_loop": lambda: ("list_directory", {"path": str(self.folder)}),
            "exhausted_budget": lambda: ("list_directory", {"path": str(self.folder / f"part-{self.step}")}),
            "failed_final_answer": lambda: ("list_directory", {"path": str(self.folder / f"part-{self.step}")}),
            "tool_failure": lambda: ("read_file", {"path": "budget-2031.txt"}),
            "research": lambda: ("read_note", {"path": notes[self.step - 1]}) if self.step <= len(notes) else None,
        }.get(self.habit, lambda: None)()
        if call and tools:
            yield StreamEvent("tool_call", tool_call=ToolCall(f"c{self.step}", *call))
        elif self.habit == "failed_final_answer":
            raise ProviderError("The scripted model fails when it has to answer")
        else:
            yield StreamEvent("content", "Here is the answer.")
        yield StreamEvent("done", stats={})


async def _no_embeddings(texts: list[str]) -> list[list[float]]:
    return [[1.0, 0.0] for _ in texts]


async def build(root: Path, recorder: Recorder, real: bool) -> Any:
    folder, vault = root / "Shared", root / "Vault"
    folder.mkdir(parents=True)
    for index in range(1, 61):
        (folder / f"part-{index}").mkdir()
    (folder / "equipment.txt").write_text(f"Equipment list\n{NOTES['Projects/Oven replacement.md']}\nMixer: Hobart, no warranty.", encoding="utf-8")
    (folder / "rota.txt").write_text(NOTES["Business/Staff.md"], encoding="utf-8")
    (folder / "ideas.txt").write_text(NOTES["Ideas/Classes.md"], encoding="utf-8")
    for name, text in NOTES.items():
        path = vault / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(f"# {path.stem}\n\n{text}{FILLER * 6}", encoding="utf-8")

    config = AppConfig(data_dir=root / "data", frontend_dist=None, knowledge_sync_s=0)
    provider: Any = RecordingOllama(config.ollama_url, recorder=recorder) if real else ScriptedModel(recorder, folder)
    app = create_app(config, ProviderRegistry([provider]))  # no lifespan: departments and plans stay off
    app.state.images = type("Images", (), {"installed": True, "generate": None})()  # as on the owner's computer
    if not real:
        app.state.knowledge.embedder = _no_embeddings
    app.state.store.save_settings({"num_ctx": NUM_CTX})
    save_permissions(app.state.store, Permissions(roots=[str(folder)]))
    app.state.knowledge.save_settings({"vaults": [{"name": "Vault", "path": str(vault), "write": True}], "auto": True})
    app.state.knowledge.add_memory("My bakery is called Harbor Lane")
    app.state.prospects.create({"name": "Northside Heating"}, origin="user")
    synced = await app.state.knowledge.sync()
    if synced["error"]:
        raise SystemExit(f"Could not index the notes: {synced['error']}")
    return app, provider


async def ask(app: Any, provider: Any, model: str, conversation: dict[str, Any], text: str, recorder: Recorder) -> dict[str, Any]:
    recorder.calls = []
    found: dict[str, Any] = {"question": text}
    calls: list[str] = []
    answer: list[str] = []
    started = time.monotonic()
    first = lambda key: found.setdefault(key, round((time.monotonic() - started) * 1000))  # noqa: E731

    async def run() -> None:
        store = app.state.store
        turn = await begin_turn(
            app, store=store, settings_store=store, conversation=store.get_conversation(conversation["id"]), content=text,
            attached=[], provider=provider, model=model, library=app.state.library, workspace=app.state.workspace, tools=app.state.tools,
        )
        first("prepare_ms")  # memories, retrieval and settings, before the model is asked
        async for line in turn:
            event = json.loads(line)
            kind = event["type"]
            if kind == "thinking":
                first("first_thinking_ms")
            elif kind == "delta":
                first("first_answer_ms")
                answer.append(event["text"])
            elif kind == "assistant_message":
                answer.clear()
            elif kind == "tool_call":
                call = event["tool_call"]
                calls.append(f"{call['name']} {json.dumps(call['arguments'], sort_keys=True)}")
            elif kind == "approval_required":
                approval = event["approval"]
                app.state.broker.resolve(approval["id"], approve=approval["risk"] != "execute")
            elif kind in ("done", "error"):
                message = event.get("message") or {}
                found["ended"], found["status"] = kind, message.get("status")
                found["error"] = message.get("error") or event.get("detail")

    try:
        await asyncio.wait_for(run(), TURN_LIMIT_S)
    except asyncio.TimeoutError:
        found["ended"], found["error"] = "too slow", f"not finished after {TURN_LIMIT_S} s"
    found["total_ms"] = round((time.monotonic() - started) * 1000)
    found["answer"] = "".join(answer)
    found["usable_answer"] = bool(found["answer"].strip()) and found["ended"] != "too slow"
    found["model_calls"], found["tool_calls"] = len(recorder.calls), calls
    found["repeated_tool_calls"] = len(calls) - len(set(calls))
    with app.state.store._connect() as conn:
        found["tool_ms"] = conn.execute(
            "SELECT COALESCE(SUM(duration_ms), 0) FROM audit_log WHERE conversation_id = ?", (conversation["id"],)
        ).fetchone()[0]
    found["steps"] = list(recorder.calls)
    return found


def total(steps: list[dict[str, Any]], key: str) -> float | None:
    values = [s[key] for s in steps if isinstance(s.get(key), (int, float))]
    return sum(values) if values else None


def show(name: str, r: dict[str, Any]) -> None:
    steps = r["steps"]
    ms = lambda v: "-" if v is None else f"{v / 1000:.1f}s"  # noqa: E731
    ns = lambda key: None if total(steps, key) is None else total(steps, key) / 1e6  # noqa: E731
    written, writing = total(steps, "eval_count"), total(steps, "eval_duration")
    print(
        f"{name:20} answer {ms(r.get('first_answer_ms')):>7}  total {ms(r['total_ms']):>7}  calls {r['model_calls']:>2}  tools {len(r['tool_calls']):>2} "
        f"(repeated {r['repeated_tool_calls']})  prompt {max((s.get('prompt_eval_count') or 0 for s in steps), default=0):>6}  "
        f"load {ms(ns('load_duration')):>6}  reading {ms(ns('prompt_eval_duration')):>6}  written {written or 0:>5}"
        f"  {written / (writing / 1e9) if written and writing else 0:>5.1f} tok/s  prepare {ms(r.get('prepare_ms')):>5}  "
        f"{'ANSWERED' if r['usable_answer'] else 'NO ANSWER'}{' (' + str(r['error'])[:60] + ')' if r.get('error') else ''}",
        flush=True,
    )


async def speed(models: list[str], batches: list[int | None]) -> None:
    """How fast each model loads, reads and writes at the context size replies use. Every prompt starts
    differently, so nothing is reused from memory."""
    import httpx

    text = " ".join(NOTES.values()) + FILLER * 12
    async with httpx.AsyncClient(base_url=AppConfig().ollama_url, timeout=TURN_LIMIT_S, verify=False) as client:
        for model in models:
            for batch in batches:
                await client.post("/api/generate", json={"model": model, "keep_alive": 0})
                await asyncio.sleep(3)
                runs = []
                for number in range(3):  # the first one loads the model and is not counted for reading and writing
                    options = {"num_ctx": NUM_CTX, "num_predict": 100, "temperature": 0, **({"num_batch": batch} if batch else {})}
                    messages = [{"role": "user", "content": f"{time.time_ns()} {number}. {text}\n\nSummarise these notes."}]
                    response = await client.post("/api/chat", json={"model": model, "messages": messages, "stream": False, "options": options})
                    body = response.json()
                    if response.status_code != 200:
                        print(f"{model:24} batch {batch or 'default'}: {body.get('error')}")
                        break
                    runs.append(body)
                else:
                    loaded = next((m for m in (await client.get("/api/ps")).json()["models"] if m["name"].startswith(model)), {})
                    counted = runs[1:]
                    rate = lambda n, d: statistics.mean(r[n] / (r[d] / 1e9) for r in counted)  # noqa: E731
                    print(
                        f"{model:24} batch {str(batch or 'default'):>7}  load {runs[0]['load_duration'] / 1e9:5.1f}s  reads {rate('prompt_eval_count', 'prompt_eval_duration'):6.0f} tok/s"
                        f"  writes {rate('eval_count', 'eval_duration'):5.1f} tok/s  prompt {counted[0]['prompt_eval_count']}"
                        f"  memory {loaded.get('size', 0) / 1e9:.1f} GB, {100 * loaded.get('size_vram', 0) / max(loaded.get('size', 1), 1):.0f}% on the GPU",
                        flush=True,
                    )
        await client.post("/api/generate", json={"model": models[-1], "keep_alive": 0})


async def main() -> None:
    parser = argparse.ArgumentParser(prog="backend.bench", description="Benchmark the chat pipeline on invented data.")
    parser.add_argument("--real", action="store_true", help="use the real Ollama model (GPU, several minutes)")
    parser.add_argument("--model", default=DEFAULT_MODEL)
    parser.add_argument("--only", help="comma-separated scenarios")
    parser.add_argument("--repeat", type=int, default=1)
    parser.add_argument("--cold", action="store_true", help="unload the model before the first scenario")
    parser.add_argument("--out", type=Path, help="write every measurement as JSON")
    parser.add_argument("--speed", help="only compare the raw speed of these models (comma-separated; GPU)")
    parser.add_argument("--batch", default="", help="with --speed: also these num_batch values, comma-separated")
    args = parser.parse_args()
    if args.speed:
        await speed(args.speed.split(","), [None, *(int(b) for b in args.batch.split(",") if b)])
        return

    # Ollama's own time for reading the prompt, also when the application does not keep it.
    ollama_module._STAT_KEYS = tuple(dict.fromkeys((*ollama_module._STAT_KEYS, "prompt_eval_duration")))
    names = args.only.split(",") if args.only else [n for n in SCENARIOS] if args.real else sorted(SCRIPTED)
    results: dict[str, list[dict[str, Any]]] = {}
    with tempfile.TemporaryDirectory(prefix="logos-bench-", ignore_cleanup_errors=True) as temporary:
        recorder = Recorder()
        app, provider = await build(Path(temporary), recorder, args.real)
        model = args.model if args.real else "scripted"
        if args.real and args.cold:
            await provider.release(model)
            await asyncio.sleep(3)
        for _ in range(args.repeat):
            for name in names:
                conversation = app.state.store.create_conversation()
                if not args.real:
                    provider.habit, provider.step = name, 0
                for number, text in enumerate(SCENARIOS.get(name, ["Go through all my folders."]), start=1):
                    found = await ask(app, provider, model, conversation, text, recorder)
                    label = f"{name}#{number}" if len(SCENARIOS.get(name, [])) > 1 else name
                    results.setdefault(label, []).append(found)
                    show(label, found)
    if args.repeat > 1:
        for name, runs in results.items():
            print(f"{name:20} median total {statistics.median(r['total_ms'] for r in runs) / 1000:.1f}s")
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps({"model": args.model if args.real else "scripted", "results": results}, indent=1, ensure_ascii=False), encoding="utf-8")


if __name__ == "__main__":
    asyncio.run(main())
