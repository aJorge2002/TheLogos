import { act, cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { StrictMode } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { Conversation, Message } from "./api/types";

const mocks = vi.hoisted(() => ({
  status: vi.fn(), models: vi.fn(), settings: vi.fn(), runtime: vi.fn(), conversations: vi.fn(), conversation: vi.fn(), createConversation: vi.fn(),
  startIncognito: vi.fn(), endIncognito: vi.fn(), sendMessage: vi.fn(), plans: vi.fn(), approvals: vi.fn(),
}));
vi.mock("./api/client", async (original) => {
  const actual = await original<typeof import("./api/client")>();
  return { ...actual, api: { ...actual.api, ...mocks } };
});
import App from "./App";

const conversation = (id: number, title: string): Conversation => ({ id, title, provider: "ollama", model: "qwen3:8b", created_at: "", updated_at: new Date().toISOString(), message_count: 1 });
const message = (id: number, conversation_id: number, content: string): Message => ({ id, conversation_id, role: "assistant", content, thinking: null, status: "complete", provider: "ollama", model: "qwen3:8b", error: null, created_at: "" });
const settle = (ms = 60) => act(async () => void (await new Promise((r) => setTimeout(r, ms))));
const settings = { default_provider: null, default_model: null, system_prompt: "Be brief", context_max_messages: 20, temperature: null, num_ctx: null };

beforeEach(() => {
  window.history.replaceState(null, "", "/?intro=0");
  mocks.status.mockResolvedValue({ status: "ok", providers: [], backend: { version: "1", uptime_seconds: 1, host: "", port: 1 }, storage: { status: "error", detail: "" }, settings });
  mocks.settings.mockResolvedValue(settings);
  mocks.models.mockResolvedValue({ status: "ok", errors: [], models: [{ id: "ollama/qwen3:8b", name: "qwen3:8b", provider: "ollama", provider_label: "Ollama", local: true, details: {} }] });
  // A new object on every poll, as from the server: the app re-renders each time.
  mocks.runtime.mockImplementation(async () => ({ models: [], memory: null, machine: { cpu: null, gpu: null }, images: { installed: false, loaded: null, generating: false, device: "" }, working: [], attention: { plans: 0, follow_ups: 0, drafts: 0, orders: 0 } }));
  mocks.conversations.mockResolvedValue([conversation(5, "Palm trees"), conversation(6, "Mutexes")]);
  mocks.conversation.mockImplementation(async (id: number) => ({ ...conversation(id, id === 5 ? "Palm trees" : "Mutexes"), messages: [message(id * 10, id, `Reply in ${id}`)] }));
  mocks.startIncognito.mockResolvedValue({ id: "s3cret", conversation: conversation(1_000_000_000, "Incognito chat") });
  mocks.endIncognito.mockResolvedValue(undefined);
});
afterEach(() => {
  cleanup();
  vi.clearAllMocks();
});

describe("the address", () => {
  it.each([false, true])("opens its chat once and stays (StrictMode: %s)", async (strict) => {
    window.history.replaceState(null, "", "/?intro=0#/chat/5");
    render(strict ? <StrictMode><App /></StrictMode> : <App />);
    await settle(200);
    expect(await screen.findByText("Reply in 5")).toBeTruthy();
    expect(window.location.hash).toBe("#/chat/5");
    expect(mocks.conversation.mock.calls.length).toBeLessThanOrEqual(strict ? 2 : 1); // seen: 44 requests in 0.8 s
  });

  it("follows the chat that is opened, and Back returns", async () => {
    render(<App />);
    fireEvent.click(await screen.findByRole("button", { name: "Palm trees" }));
    expect(await screen.findByText("Reply in 5")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Mutexes" }));
    expect(await screen.findByText("Reply in 6")).toBeTruthy();
    act(() => window.history.back());
    expect(await screen.findByText("Reply in 5")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "New chat" }));
    await settle();
    expect(window.location.hash).toBe("#/chat");
    expect(screen.getByText("What are you working on?")).toBeTruthy();
  });

  it("of a new chat appears with its first message", async () => {
    mocks.createConversation.mockResolvedValue(conversation(7, "New conversation"));
    mocks.sendMessage.mockImplementation(async function* () {
      yield { type: "start", provider: "ollama", model: "qwen3:8b" };
      yield { type: "done", message: message(71, 7, "Hello there"), content: "", tool_calls: [], stats: {} };
    });
    render(<App />);
    await settle();
    fireEvent.change(screen.getByLabelText("Message"), { target: { value: "Hi" } });
    await act(async () => fireEvent.click(screen.getByRole("button", { name: "Send message" })));
    expect(await screen.findByText("Hello there")).toBeTruthy();
    await waitFor(() => expect(window.location.hash).toBe("#/chat/7"));
    expect(mocks.conversation).not.toHaveBeenCalled();
  });

  it("of a deleted chat falls back to a new one", async () => {
    const { ApiError } = await import("./api/client");
    mocks.conversation.mockRejectedValue(new ApiError("Conversation 99 not found", 404));
    window.history.replaceState(null, "", "/?intro=0#/chat/99");
    render(<App />);
    expect(await screen.findByText("Conversation 99 not found")).toBeTruthy();
    await waitFor(() => expect(window.location.hash).toBe("#/chat"));
  });

  it("opens each workspace", async () => {
    mocks.plans.mockResolvedValue([]);
    mocks.approvals.mockResolvedValue([]);
    render(<App />);
    await settle();
    fireEvent.click(screen.getByRole("button", { name: "Plans" }));
    expect(window.location.hash).toBe("#/plans");
    expect(await screen.findByText("No plans yet")).toBeTruthy();
  });
});

it("leaves an incognito chat when a saved one is opened", async () => {
  render(<App />);
  fireEvent.click(await screen.findByRole("button", { name: "Incognito chat" }));
  expect(await screen.findByText(/Nothing from this chat is saved/)).toBeTruthy();
  expect(window.location.hash).not.toContain("1000000000"); // it never gets an address
  await act(async () => fireEvent.click(screen.getByRole("button", { name: "Mutexes" })));
  expect(await screen.findByText("Reply in 6")).toBeTruthy();
  expect(mocks.endIncognito).toHaveBeenCalledWith("s3cret");
  expect(window.location.hash).toBe("#/chat/6");
});

it("does not take the focus from a settings field while the page behind updates", async () => {
  render(<App />);
  await settle();
  fireEvent.click(screen.getByRole("button", { name: "Settings" }));
  const field = await screen.findByLabelText("System prompt");
  field.focus();
  const before = mocks.runtime.mock.calls.length;
  await act(async () => void document.dispatchEvent(new Event("visibilitychange"))); // a poll
  await settle();
  expect(mocks.runtime.mock.calls.length).toBeGreaterThan(before);
  expect(document.activeElement).toBe(field);
});
