import { act, cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { Message, ModelInfo, Runtime } from "../api/types";
import { dayGroup, formatMs, formatTokens } from "../lib/format";
import { highlight } from "../lib/highlight";
import { formatRoute, parseRoute } from "../lib/route";
import { ChatView } from "./ChatView";
import { Composer } from "./Composer";
import { MessageItem } from "./MessageItem";
import { ModelSelector } from "./ModelSelector";
import { RuntimePanel, runtimeLine } from "./RuntimePanel";

afterEach(cleanup);

const runtime: Runtime = {
  models: [{ name: "qwen3:8b", provider: "ollama", size_bytes: 6_000_000_000, gpu_bytes: 4_500_000_000, context_length: 16384, expires_at: null }],
  memory: { total_bytes: 32 * 1024 ** 3, available_bytes: 8 * 1024 ** 3 },
  machine: { cpu: null, gpu: "Intel(R) Arc(TM) 140V GPU" },
  images: { installed: true, loaded: null, generating: false, device: "GPU" },
  working: [],
  attention: { plans: 0, follow_ups: 0, drafts: 0, orders: 0 },
};
const reply = (overrides: Partial<Message> = {}): Message => ({
  id: 2, conversation_id: 1, role: "assistant", content: "Hello", thinking: null, status: "complete", provider: "ollama", model: "qwen3:8b", error: null, created_at: "2026-01-01T00:00:00Z", ...overrides,
});
const stats = { duration_ms: 3200, first_token_ms: 800, load_ms: 40, prompt_tokens: 1200, completion_tokens: 90, tokens_per_second: 15, context_size: 16384 };

describe("addresses", () => {
  it("survive a round trip, and nonsense opens the chat", () => {
    for (const hash of ["#/chat", "#/chat/12", "#/studio", "#/studio/7", "#/business/outreach", "#/plans", "#/library"]) expect(formatRoute(parseRoute(hash))).toBe(hash);
    expect(parseRoute("")).toEqual({ page: "chat", id: null });
    expect(parseRoute("#/studio/x1")).toEqual({ page: "studio", project: null });
    expect(parseRoute("#/business/nope")).toEqual({ page: "business", tab: "floor" });
  });
});

describe("runtime", () => {
  it("says the one thing that matters most", () => {
    const at = (r: Runtime | null, health: "ok" | "down" | "degraded" = "ok", generating: string | null = null) => runtimeLine({ runtime: r, health, generating }).text;
    expect(at(runtime)).toBe("qwen3:8b in memory");
    expect(at({ ...runtime, models: [] })).toBe("Ready, no model loaded");
    expect(at(runtime, "ok", "qwen3:8b")).toBe("qwen3:8b is answering");
    expect(runtimeLine({ runtime, health: "ok", generating: "qwen3:8b", asking: true })).toEqual({ tone: "attention", text: "Waiting for your approval" });
    expect(at(runtime, "down", "qwen3:8b")).toBe("Server not reachable");
    expect(at(null, "degraded")).toBe("Model provider not reachable");
  });

  it("shows real placement and memory on request", () => {
    render(<RuntimePanel runtime={runtime} health="ok" generating={null} onSystem={() => undefined} />);
    expect(screen.queryByText("75% GPU, 25% CPU")).toBeNull();
    fireEvent.click(screen.getByRole("button", { expanded: false }));
    expect(screen.getByText("75% GPU, 25% CPU")).toBeTruthy();
    expect(screen.getByText("24 GB of 32 GB")).toBeTruthy();
    expect(screen.getByText("Intel Arc 140V GPU")).toBeTruthy();
  });
});

describe("a reply's measurements", () => {
  it("show speed at once and the rest on request", () => {
    render(<MessageItem message={reply({ stats })} />);
    fireEvent.click(screen.getByRole("button", { name: "3.2 s, 15 tokens/s" }));
    const details = screen.getByRole("dialog", { name: "Reply details" });
    expect(details.textContent).toContain("1,290 of 16K");
    expect(details.textContent).not.toContain("Loading the model"); // it was already in memory
  });

  it("are absent when nothing was measured", () => {
    render(<MessageItem message={reply()} />);
    expect(screen.queryByTitle("How this reply was made")).toBeNull();
  });

  it("explain the wait before the first word", () => {
    const waiting = reply({ content: "", status: "streaming" });
    const { rerender } = render(<MessageItem message={waiting} modelReady={false} />);
    expect(screen.getByText(/Loading qwen3:8b into memory/)).toBeTruthy();
    rerender(<MessageItem message={waiting} modelReady />);
    expect(screen.getByText(/Reading the conversation/)).toBeTruthy();
  });

  it("follow the newest reasoning while it is written, unless the reader scrolled up", () => {
    const thinking = (text: string) => reply({ content: "", thinking: text, status: "streaming", created_at: new Date(Date.now() - 65_000).toISOString() });
    const { container, rerender } = render(<MessageItem message={thinking("First")} />);
    const box = container.querySelector("details > div") as HTMLDivElement;
    Object.defineProperties(box, { scrollHeight: { value: 900, configurable: true }, clientHeight: { value: 200 } });
    rerender(<MessageItem message={thinking("First. Second")} />);
    expect(box.scrollTop).toBe(900);
    expect(container.querySelector("summary")!.textContent).toContain("1m 5s");
    box.scrollTop = 100;
    fireEvent.scroll(box);
    rerender(<MessageItem message={thinking("First. Second. Third")} />);
    expect(box.scrollTop).toBe(100);
    rerender(<MessageItem message={reply({ thinking: "First", content: "Done" })} />);
    expect(container.querySelector("details")!.open).toBe(false);
  });

  it("fill the context meter", () => {
    render(<Composer value="" onChange={vi.fn()} onSend={vi.fn()} onStop={vi.fn()} streaming={false} disabled={false} context={{ used: 1290, size: 16384 }} />);
    expect(screen.getByText("1,290 of 16K context")).toBeTruthy();
  });
});

it("asks the last question again, only from the last reply", () => {
  const onRetry = vi.fn();
  const asked = (id: number, content: string): Message => reply({ id, role: "user", content });
  render(<ChatView conversationId={1} loading={false} messages={[asked(1, "First"), reply({ id: 2 }), asked(3, "Second"), reply({ id: 4, status: "error", error: "Cannot reach Ollama", content: "" })]} onRetry={onRetry} />);
  fireEvent.click(screen.getByRole("button", { name: "Ask again" }));
  expect(onRetry.mock.calls[0][0].content).toBe("Second");
});

describe("the model menu", () => {
  const model = (name: string, local = true): ModelInfo => ({ id: `ollama/${name}`, name, provider: "ollama", provider_label: "Ollama", local, details: { size: 5_200_000_000, details: { parameter_size: "8.2B", quantization_level: "Q4_K_M" } } });

  it("shows what each model is and which one is in memory, by mouse or keyboard", async () => {
    const onChange = vi.fn();
    render(<ModelSelector models={[model("qwen3:8b"), model("big:70b", false)]} value="ollama/qwen3:8b" onChange={onChange} loading={false} error={null} loaded={runtime.models} />);
    fireEvent.click(screen.getByRole("button", { name: "Model: qwen3:8b" }));
    const [first, second] = screen.getAllByRole("option");
    expect(first.textContent).toContain("in memory");
    expect(first.textContent).toContain("8.2B parameters, Q4_K_M, 5.2 GB");
    expect(second.textContent).toContain("messages leave this computer");
    expect(document.activeElement).toBe(first);
    fireEvent.keyDown(first, { key: "ArrowDown" });
    expect(document.activeElement).toBe(second);
    await act(async () => void fireEvent.keyDown(second, { key: "Enter" }));
    expect(onChange).toHaveBeenCalledWith("ollama/big:70b");
    expect(screen.queryByRole("listbox")).toBeNull();
  });
});

describe("highlighting", () => {
  it("never changes the code", () => {
    const code = "def f(x):  # note 'x'\n    return \"# not a comment\" if x else None\n";
    const tokens = highlight(code, "python");
    expect(tokens.map((t) => t.text).join("")).toBe(code);
    expect(tokens.filter((t) => t.kind === "comment").map((t) => t.text)).toEqual(["# note 'x'"]);
    expect(tokens.filter((t) => t.kind === "keyword").map((t) => t.text)).toEqual(["def", "return", "if", "else", "None"]);
    for (const name of ["constructor", "__proto__", "toString"]) expect(highlight(code, name)).toEqual([{ text: code }]);
    expect(highlight(code, "brainfuck")).toEqual([{ text: code }]);
    expect(highlight("SELECT 1 -- all", "sql").map((t) => t.kind)).toEqual(["keyword", undefined, "comment"]);
  });
});

it("formats measurements and groups chats by the user's own days", () => {
  expect([formatMs(480), formatMs(3200), formatMs(72_000)]).toEqual(["480 ms", "3.2 s", "1m 12s"]);
  expect([formatTokens(940), formatTokens(16384)]).toEqual(["940", "16K"]);
  const now = new Date(2026, 11, 24, 0, 30);
  const at = (day: number, hour: number) => dayGroup(new Date(2026, 11, day, hour).toISOString(), now);
  expect([at(24, 0), at(23, 23), at(20, 9), at(2, 9)]).toEqual(["Today", "Yesterday", "This week", "This month"]);
});
