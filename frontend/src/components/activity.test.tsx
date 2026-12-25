import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { Approval, Message } from "../api/types";
import { activityOf } from "../lib/activity";
import { Composer } from "./Composer";
import { MessageItem } from "./MessageItem";

afterEach(cleanup);

let ids = 0;
function message(role: Message["role"], overrides: Partial<Message> = {}): Message {
  return {
    id: ++ids, conversation_id: 1, role, content: "", thinking: null, status: role === "assistant" ? "streaming" : "complete",
    provider: "ollama", model: "m", error: null, created_at: new Date().toISOString(), ...overrides,
  };
}
const call = (id: string, name = "read_note") => ({ id, name, arguments: {} });
const label = (messages: Message[], approvals = {}, ready: boolean | null = true) => activityOf(messages, approvals, ready)?.label;

describe("what a reply is doing", () => {
  const user = message("user", { content: "Read my notes" });

  it("follows a reply from loading to writing", () => {
    expect(activityOf([user], {}, true)).toBeNull();
    expect(label([user, message("assistant")], {}, false)).toBe("Loading m into memory");
    expect(label([user, message("assistant")])).toBe("Reading the conversation");
    expect(label([user, message("assistant", { thinking: "Hm" })])).toBe("Thinking");
    expect(label([user, message("assistant", { thinking: "Hm", content: "You" })])).toBe("Writing the answer");
  });

  it("names the tool that runs, then the step that reads its result", () => {
    const asked = message("assistant", { status: "complete", tool_calls: [call("a")] });
    expect(activityOf([user, asked], {}, true)).toMatchObject({ phase: "tools", label: "Read a note", step: null });
    const result = message("tool", { tool_call_id: "a" });
    expect(activityOf([user, asked, result, message("assistant")], {}, true)).toMatchObject({ label: "Reading the results", step: 2 });
    expect(label([user, asked, result, message("assistant", { final: true })])).toBe("Preparing the answer");
  });

  it("counts tools that run together, and puts a waiting approval first", () => {
    const asked = message("assistant", { status: "complete", tool_calls: [call("a"), call("b")] });
    expect(label([user, asked])).toBe("Running 2 tools");
    expect(activityOf([user, asked], { b: {} as Approval }, true)).toMatchObject({ phase: "approval", label: "Waiting for your approval" });
  });

  it("is shown beside the Stop button while a reply runs", () => {
    render(
      <Composer value="" onChange={vi.fn()} onSend={vi.fn()} onStop={vi.fn()} disabled={false} streaming activity={{ phase: "tools", label: "Read a note", since: new Date().toISOString(), step: 3 }} />,
    );
    expect(screen.getByText("Read a note")).toBeTruthy();
    expect(screen.getByText("step 3")).toBeTruthy();
    expect(screen.getByRole("button", { name: "Stop generating" })).toBeTruthy();
  });
});

describe("a reply written before the model was done looking", () => {
  it("says so under the answer", () => {
    render(<MessageItem message={message("assistant", { status: "complete", content: "Eight notes.", stats: { duration_ms: 1000, stopped: "steps" } })} />);
    expect(screen.getByText(/steps were used up/)).toBeTruthy();
  });

  it("says nothing under an ordinary one", () => {
    render(<MessageItem message={message("assistant", { status: "complete", content: "Hi.", stats: { duration_ms: 1000 } })} />);
    expect(screen.queryByText(/Answered with what was found/)).toBeNull();
  });
});
