import { act, cleanup, fireEvent, render, renderHook, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { Conversation, Message, StreamEvent, Summary } from "../api/types";

const mocks = vi.hoisted(() => ({
  conversations: vi.fn(),
  conversation: vi.fn(),
  sendMessage: vi.fn(),
}));

vi.mock("../api/client", async (original) => {
  const actual = await original<typeof import("../api/client")>();
  return { ...actual, api: { ...actual.api, ...mocks } };
});

import { useChat } from "../hooks/useChat";
import { ChatView } from "./ChatView";

function message(id: number, role: Message["role"], content: string, extra: Partial<Message> = {}): Message {
  return {
    id,
    conversation_id: 7,
    role,
    content,
    thinking: null,
    status: "complete",
    provider: "ollama",
    model: "m",
    error: null,
    created_at: "2026-12-01T00:00:00Z",
    ...extra,
  } as Message;
}

function summary(id: number, through: number, content = "Goal: a bakery site"): Summary {
  return {
    id,
    conversation_id: 7,
    through_message_id: through,
    content,
    folded_count: through,
    provider: "ollama",
    model: "m",
    created_at: "2026-12-01T00:00:00Z",
  };
}

const conv: Conversation = {
  id: 7,
  title: "Bakery",
  provider: null,
  model: null,
  created_at: "",
  updated_at: "",
  message_count: 4,
};

beforeEach(() => {
  mocks.conversations.mockResolvedValue([conv]);
});
afterEach(() => {
  cleanup();
  vi.clearAllMocks();
});

const four = [message(1, "user", "first"), message(2, "assistant", "second"), message(3, "user", "third"), message(4, "assistant", "fourth")];

function order(): string[] {
  const names = ["first", "second", "third", "fourth"].filter((t) => screen.queryByText(t));
  const found: [string, Element][] = names.map((t) => [t, screen.getByText(t)]);
  for (const el of screen.queryAllByTestId("summary-divider")) found.push(["DIVIDER", el]);
  found.sort(([, a], [, b]) => (a.compareDocumentPosition(b) & Node.DOCUMENT_POSITION_FOLLOWING ? -1 : 1));
  return found.map(([name]) => name);
}

describe("condensed-messages divider", () => {
  it("is drawn after the last covered message", () => {
    render(<ChatView conversationId={7} messages={four} loading={false} summaries={[summary(1, 2)]} />);
    expect(order()).toEqual(["first", "second", "DIVIDER", "third", "fourth"]);
    expect(screen.getByText("Earlier messages condensed for the model")).toBeTruthy();
  });

  it("attaches to the previous visible message when the covered one is a hidden tool result", () => {
    const withTool = [
      message(1, "user", "first"),
      message(2, "assistant", "second", { tool_calls: [{ id: "c1", name: "read_file", arguments: {} }] as never }),
      message(3, "tool", "result", { tool_call_id: "c1", tool_name: "read_file" }),
      message(4, "user", "third"),
    ];
    render(<ChatView conversationId={7} messages={withTool} loading={false} summaries={[summary(1, 3)]} />);
    expect(order()).toEqual(["first", "second", "DIVIDER", "third"]);
  });

  it("shows and hides the summary text", () => {
    render(<ChatView conversationId={7} messages={four} loading={false} summaries={[summary(1, 2, "Goal: a bakery site")]} />);
    expect(screen.queryByText("Goal: a bakery site")).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Show summary" }));
    expect(screen.getByText("Goal: a bakery site")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Hide summary" }));
    expect(screen.queryByText("Goal: a bakery site")).toBeNull();
  });

  it("renders summary text as plain text, never HTML", () => {
    render(<ChatView conversationId={7} messages={four} loading={false} summaries={[summary(1, 2, "<b>bold</b>")]} />);
    fireEvent.click(screen.getByRole("button", { name: "Show summary" }));
    expect(screen.getByText("<b>bold</b>")).toBeTruthy();
  });
});

describe("useChat summaries", () => {
  it("loads summaries with the conversation", async () => {
    mocks.conversation.mockResolvedValue({ ...conv, messages: four, summaries: [summary(1, 2)] });
    const { result } = renderHook(() => useChat());
    await act(() => result.current.openConversation(7));
    expect(result.current.summaries.map((s) => s.id)).toEqual([1]);
  });

  it("appends a summary on a compacted event", async () => {
    mocks.conversation.mockResolvedValue({ ...conv, messages: four, summaries: [] });
    mocks.sendMessage.mockImplementation(async function* (): AsyncGenerator<StreamEvent> {
      yield { type: "start", provider: "ollama", model: "m", conversation: conv, user_message: message(5, "user", "q"), assistant_message: message(6, "assistant", "") } as StreamEvent;
      yield { type: "notice", text: "Condensing earlier messages…" } as StreamEvent;
      yield { type: "compacted", summary: summary(9, 4) } as StreamEvent;
      yield { type: "done", message: null, content: "ok", tool_calls: [], stats: {} } as unknown as StreamEvent;
    });
    const { result } = renderHook(() => useChat());
    await act(() => result.current.openConversation(7));
    await act(async () => {
      await result.current.send("q", { id: "ollama/m", name: "m", provider: "ollama" } as never);
    });
    expect(result.current.summaries.map((s) => s.id)).toEqual([9]);
  });
});
