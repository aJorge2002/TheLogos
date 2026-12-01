import { act, cleanup, render, renderHook, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { Attachment, Conversation, StreamEvent } from "../api/types";

const mocks = vi.hoisted(() => ({
  conversations: vi.fn(),
  conversation: vi.fn(),
  createConversation: vi.fn(),
  startIncognito: vi.fn(),
  endIncognito: vi.fn(),
  endIncognitoOnClose: vi.fn(),
  sendMessage: vi.fn(),
}));

vi.mock("../api/client", async (original) => {
  const actual = await original<typeof import("../api/client")>();
  return { ...actual, api: { ...actual.api, ...mocks } };
});

import { api } from "../api/client";
import { AttachmentList } from "../components/Attachments";
import { FileUrlContext } from "../components/files";
import { Markdown } from "../components/Markdown";
import { useChat } from "./useChat";

const secret: Conversation = {
  id: 1_000_000_000,
  title: "Incognito chat",
  provider: null,
  model: null,
  created_at: "",
  updated_at: "",
  message_count: 0,
};
const model = { id: "ollama/qwen3:8b", name: "qwen3:8b", provider: "ollama" } as never;

beforeEach(() => {
  mocks.conversations.mockResolvedValue([]);
  mocks.startIncognito.mockResolvedValue({ id: "s3cr3t", conversation: secret });
  mocks.endIncognito.mockResolvedValue(undefined);
  mocks.sendMessage.mockImplementation(async function* (): AsyncGenerator<StreamEvent> {
    yield { type: "start", conversation: { ...secret, message_count: 2 } } as StreamEvent;
    yield { type: "done", message: null, content: "ok", tool_calls: [], stats: {} } as unknown as StreamEvent;
  });
});
afterEach(() => {
  cleanup();
  vi.clearAllMocks();
});

describe("incognito chats", () => {
  it("send to the incognito chat and never appear in the history", async () => {
    const { result } = renderHook(() => useChat());
    await act(() => result.current.startIncognito());
    expect(result.current.incognitoId).toBe("s3cr3t");
    expect(result.current.activeConversation?.title).toBe("Incognito chat");

    await act(async () => {
      await result.current.send("a secret", model);
    });
    expect(mocks.sendMessage.mock.calls[0][3]).toBe("s3cr3t");
    expect(mocks.createConversation).not.toHaveBeenCalled();
    expect(result.current.conversations).toEqual([]);
  });

  it("end, deleting everything, as soon as the user leaves", async () => {
    const { result } = renderHook(() => useChat());
    await act(() => result.current.startIncognito());
    act(() => result.current.newConversation());
    expect(mocks.endIncognito).toHaveBeenCalledWith("s3cr3t");
    expect(result.current.incognitoId).toBeNull();
    expect(result.current.messages).toEqual([]);
  });

  it("end when the window closes", async () => {
    const { result } = renderHook(() => useChat());
    await act(() => result.current.startIncognito());
    window.dispatchEvent(new Event("pagehide"));
    expect(mocks.endIncognitoOnClose).toHaveBeenCalledWith("s3cr3t");
  });

  it("show their own files, never cached in the Library", async () => {
    const photo: Attachment = { id: 3, name: "me.png", kind: "image", format: "png" };
    render(
      <FileUrlContext.Provider value={(id) => api.incognitoFileUrl("s3cr3t", id)}>
        <AttachmentList attachments={[photo]} />
        <Markdown text="![made here](/api/incognito/s3cr3t/library/4/file)" />
      </FileUrlContext.Provider>,
    );
    await waitFor(() => expect(screen.getByRole("img", { name: "me.png" })).toBeTruthy());
    expect(screen.getByRole("img", { name: "me.png" }).getAttribute("src")).toBe("/api/incognito/s3cr3t/library/3/file");
    expect(screen.getByRole("img", { name: "made here" }).getAttribute("src")).toBe("/api/incognito/s3cr3t/library/4/file");
  });
});
