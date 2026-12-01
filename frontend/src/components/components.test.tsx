import { act, cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { Message } from "../api/types";
import { Composer } from "./Composer";
import { Markdown } from "./Markdown";
import { MessageItem } from "./MessageItem";

afterEach(cleanup);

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

describe("Markdown", () => {
  it("renders code blocks with language label and copies their content", async () => {
    const writeText = vi.fn(async () => undefined);
    Object.assign(navigator, { clipboard: { writeText } });
    render(<Markdown text={"Intro\n\n```python\nprint('hi')\n```"} />);

    expect(screen.getByText("python")).toBeTruthy();
    await act(async () => {
      fireEvent.click(screen.getByRole("button", { name: "Copy code" }));
    });
    expect(writeText).toHaveBeenCalledWith("print('hi')");
    expect(screen.getByRole("button", { name: "Copied" })).toBeTruthy();
  });

  it("renders GFM tables and does not render raw HTML", () => {
    const { container } = render(<Markdown text={"| a | b |\n|---|---|\n| 1 | 2 |\n\n<script>alert(1)</script><b>raw</b>"} />);
    expect(container.querySelector("table")).toBeTruthy();
    expect(container.querySelector("script")).toBeNull();
    expect(container.querySelector("b")).toBeNull();
  });

  it("opens links in a new tab without opener access", () => {
    render(<Markdown text="[site](https://example.com)" />);
    const link = screen.getByRole("link", { name: "site" });
    expect(link.getAttribute("target")).toBe("_blank");
    expect(link.getAttribute("rel")).toContain("noopener");
  });

  it("shows images only from the Library, never from the internet or made-up paths", () => {
    const { container } = render(
      <Markdown text={"![ours](/api/library/4/file) ![web](https://example.com/x.png) ![guess](C:/Users/x.png)"} />,
    );
    const sources = [...container.querySelectorAll("img")].map((img) => img.getAttribute("src"));
    expect(sources).toEqual(["/api/library/4/file"]);
    expect(screen.getByText("web")).toBeTruthy();
    expect(screen.getByText("guess")).toBeTruthy();
  });
});

describe("MessageItem", () => {
  it("shows a stopped label for cancelled replies", () => {
    render(<MessageItem message={message({ content: "Partial", status: "cancelled" })} />);
    expect(screen.getByText("Stopped")).toBeTruthy();
    expect(screen.getByText("Partial")).toBeTruthy();
  });

  it("shows provider errors", () => {
    render(<MessageItem message={message({ status: "error", error: "Cannot reach Ollama" })} />);
    expect(screen.getByRole("alert").textContent).toContain("Cannot reach Ollama");
  });

  it("shows a generating indicator while streaming with no content", () => {
    render(<MessageItem message={message({ status: "streaming" })} />);
    expect(screen.getByLabelText("Generating")).toBeTruthy();
  });

  it("renders reasoning separately from the answer", () => {
    render(<MessageItem message={message({ content: "Answer", thinking: "Deliberation" })} />);
    expect(screen.getByText("Reasoning")).toBeTruthy();
    expect(screen.getByText("Deliberation")).toBeTruthy();
  });

  it("renders user messages as plain text", () => {
    render(<MessageItem message={message({ role: "user", content: "**not bold**" })} />);
    expect(screen.getByText("**not bold**")).toBeTruthy();
  });
});

describe("Composer", () => {
  const base = { value: "Hello", onChange: () => {}, onSend: () => {}, onStop: () => {}, streaming: false, disabled: false };

  it("sends on Enter but not on Shift+Enter", () => {
    const onSend = vi.fn();
    render(<Composer {...base} onSend={onSend} />);
    const box = screen.getByLabelText("Message");
    fireEvent.keyDown(box, { key: "Enter", shiftKey: true });
    expect(onSend).not.toHaveBeenCalled();
    fireEvent.keyDown(box, { key: "Enter" });
    expect(onSend).toHaveBeenCalledOnce();
  });

  it("does not send blank or disabled input", () => {
    const onSend = vi.fn();
    const { rerender } = render(<Composer {...base} value="   " onSend={onSend} />);
    fireEvent.keyDown(screen.getByLabelText("Message"), { key: "Enter" });
    rerender(<Composer {...base} disabled disabledReason="No model" onSend={onSend} />);
    fireEvent.keyDown(screen.getByLabelText("Message"), { key: "Enter" });
    expect(onSend).not.toHaveBeenCalled();
    expect(screen.getByPlaceholderText("No model")).toBeTruthy();
  });

  it("offers Stop while streaming, also via Escape", () => {
    const onStop = vi.fn();
    render(<Composer {...base} streaming onStop={onStop} />);
    fireEvent.click(screen.getByRole("button", { name: "Stop generating" }));
    fireEvent.keyDown(screen.getByLabelText("Message"), { key: "Escape" });
    expect(onStop).toHaveBeenCalledTimes(2);
    expect(screen.queryByRole("button", { name: "Send message" })).toBeNull();
  });
});
