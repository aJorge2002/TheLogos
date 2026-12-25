import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { Approval, Message } from "../api/types";
import { ChatView } from "./ChatView";
import { ToolCallCard, toolState } from "./ToolCallCard";

afterEach(cleanup);

const call = { id: "c1", name: "read_file", arguments: { path: "C:\\Notes\\stoics.md" } };

function message(overrides: Partial<Message>): Message {
  return {
    id: 1,
    conversation_id: 1,
    role: "assistant",
    content: "",
    thinking: null,
    status: "complete",
    provider: "ollama",
    model: "qwen3:8b",
    error: null,
    created_at: "2026-01-01T00:00:00Z",
    ...overrides,
  };
}

const approval: Approval = {
  id: "ap1",
  tool: "read_file",
  arguments: call.arguments,
  risk: "read",
  reason: "Your permission settings ask first",
  tool_call_id: "c1",
  conversation_id: 1,
  kind: "rule",
  created_at: "",
  expires_at: "",
};

describe("ToolCallCard", () => {
  it("asks for approval and reports the decision", () => {
    const onDecide = vi.fn();
    render(<ToolCallCard call={call} approval={approval} live onDecide={onDecide} />);
    expect(screen.getByText("Allow The Logos to read this file?")).toBeTruthy();
    expect(screen.getByText("C:\\Notes\\stoics.md")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Allow once" }));
    fireEvent.click(screen.getByRole("button", { name: "Deny" }));
    expect(onDecide.mock.calls).toEqual([
      [approval, true],
      [approval, false],
    ]);
  });

  it("offers Allow for this conversation for rule approvals", () => {
    const onDecide = vi.fn();
    render(<ToolCallCard call={call} approval={approval} live onDecide={onDecide} />);
    fireEvent.click(screen.getByRole("button", { name: "Allow for this conversation" }));
    expect(onDecide).toHaveBeenCalledWith(approval, true, true);
  });

  it("shows the code of a script and explains safeguard approvals", () => {
    const script = { id: "c2", name: "run_python", arguments: { code: "import os\nos.remove('notes.txt')" } };
    const danger: Approval = {
      ...approval,
      id: "ap2",
      tool: "run_python",
      tool_call_id: "c2",
      risk: "execute",
      kind: "danger",
      reason: "Safeguard: this deletes or moves files",
      arguments: script.arguments,
    };
    render(<ToolCallCard call={script} approval={danger} live onDecide={() => {}} />);
    expect(screen.getByText("Allow The Logos to run this Python script?")).toBeTruthy();
    expect(screen.getByTestId("tool-call").querySelector("pre")!.textContent).toContain("os.remove('notes.txt')");
    expect(screen.getByText("python")).toBeTruthy();
    expect(screen.getByText("Safeguard: this deletes or moves files")).toBeTruthy();
    // A safeguard approval can only be given once, never for the whole conversation.
    expect(screen.queryByRole("button", { name: "Allow for this conversation" })).toBeNull();
    expect(screen.getByRole("button", { name: "Allow once" })).toBeTruthy();
  });

  it("shows what write_file would write", () => {
    const write = { id: "c3", name: "write_file", arguments: { path: "essay.md", content: "# On virtue", mode: "create" } };
    render(<ToolCallCard call={write} live={false} />);
    expect(screen.getByText("essay.md")).toBeTruthy();
    expect(screen.getByText("# On virtue")).toBeTruthy();
  });

  it("disables the buttons while a decision is being sent", () => {
    render(<ToolCallCard call={call} approval={approval} deciding live onDecide={() => {}} />);
    expect((screen.getByRole("button", { name: "Allow once" }) as HTMLButtonElement).disabled).toBe(true);
  });

  it("shows the result of a completed call", () => {
    const result = message({ id: 2, role: "tool", content: "Marcus, Seneca", tool_call_id: "c1" });
    render(<ToolCallCard call={call} result={result} live={false} />);
    expect(screen.getByText("Done")).toBeTruthy();
    expect(screen.getByText("Marcus, Seneca")).toBeTruthy();
  });

  it("classifies every state", () => {
    const ok = message({ role: "tool", status: "complete", content: "x" });
    const denied = message({ role: "tool", status: "error", content: "The user denied this action; 'read_file' was not run." });
    const failed = message({ role: "tool", status: "error", content: "Error: not found" });
    expect(toolState(undefined, approval, true)).toBe("awaiting");
    expect(toolState(undefined, undefined, true)).toBe("running");
    expect(toolState(undefined, undefined, false)).toBe("not-run");
    expect(toolState(ok, undefined, false)).toBe("done");
    expect(toolState(denied, undefined, false)).toBe("denied");
    expect(toolState(failed, undefined, false)).toBe("failed");
  });
});

describe("ChatView with tools", () => {
  it("shows tool results inside their call and continues the reply without a second header", () => {
    const messages = [
      message({ id: 1, role: "user", content: "What is in my notes?" }),
      message({ id: 2, tool_calls: [call] }),
      message({ id: 3, role: "tool", content: "Marcus, Seneca", tool_call_id: "c1", tool_name: "read_file" }),
      message({ id: 4, content: "Your notes mention Marcus and Seneca." }),
    ];
    const { container } = render(<ChatView conversationId={1} messages={messages} loading={false} />);
    expect(screen.getAllByTestId("tool-call")).toHaveLength(1);
    expect(screen.getByText("Your notes mention Marcus and Seneca.")).toBeTruthy();
    // One "Logos" header for the whole turn.
    expect(container.querySelectorAll("article header")).toHaveLength(1);
  });

  it("passes pending approvals to the right card", () => {
    const messages = [message({ id: 1, role: "user", content: "Read it" }), message({ id: 2, tool_calls: [call] })];
    render(
      <ChatView conversationId={1} messages={messages} loading={false} live approvals={{ c1: approval }} onDecide={() => {}} />,
    );
    expect(screen.getByRole("group", { name: "Approval request" })).toBeTruthy();
  });
});
