import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { Attachment, Message } from "../api/types";
import { AttachmentList } from "./Attachments";
import { Composer } from "./Composer";
import { shapeOf } from "./LibraryPanel";
import { MessageItem } from "./MessageItem";
import { ToolCallCard } from "./ToolCallCard";

afterEach(cleanup);

const photo: Attachment = { id: 7, name: "product.png", kind: "image", format: "png" };
const sheet: Attachment = { id: 8, name: "sales.csv", kind: "dataset", format: "csv" };

function message(overrides: Partial<Message>): Message {
  return {
    id: 1,
    conversation_id: 1,
    role: "user",
    content: "",
    thinking: null,
    status: "complete",
    provider: null,
    model: null,
    error: null,
    created_at: "",
    ...overrides,
  };
}

describe("AttachmentList", () => {
  it("shows images from the library and files as chips", () => {
    render(<AttachmentList attachments={[photo, sheet]} />);
    expect(screen.getByRole("img", { name: "product.png" }).getAttribute("src")).toBe("/api/library/7/file");
    expect(screen.getByText("sales.csv")).toBeTruthy();
  });

  it("can remove an attachment", () => {
    const onRemove = vi.fn();
    render(<AttachmentList attachments={[photo]} onRemove={onRemove} />);
    fireEvent.click(screen.getByRole("button", { name: "Remove product.png" }));
    expect(onRemove).toHaveBeenCalledWith(photo);
  });
});

describe("Composer with attachments", () => {
  const base = { value: "", onChange: () => {}, onStop: () => {}, streaming: false, disabled: false };

  it("can send an attachment without text", () => {
    const onSend = vi.fn();
    render(<Composer {...base} onSend={onSend} attachments={[photo]} onAttach={() => {}} />);
    fireEvent.click(screen.getByRole("button", { name: "Send message" }));
    expect(onSend).toHaveBeenCalledOnce();
  });

  it("waits for uploads to finish before sending", () => {
    const onSend = vi.fn();
    render(<Composer {...base} value="hi" onSend={onSend} attachments={[]} onAttach={() => {}} attaching={1} />);
    expect((screen.getByRole("button", { name: "Send message" }) as HTMLButtonElement).disabled).toBe(true);
    expect(screen.getByText(/Adding 1 file to the library/)).toBeTruthy();
  });

  it("hands chosen files to onAttach", () => {
    const onAttach = vi.fn();
    render(<Composer {...base} onSend={() => {}} onAttach={onAttach} />);
    const file = new File(["x"], "ref.png", { type: "image/png" });
    fireEvent.change(screen.getByLabelText("Files to attach"), { target: { files: [file] } });
    expect(onAttach).toHaveBeenCalledWith([file]);
  });

  it("has no attach button when attaching is not offered", () => {
    render(<Composer {...base} onSend={() => {}} />);
    expect(screen.queryByRole("button", { name: "Attach files" })).toBeNull();
  });
});

describe("images in the conversation", () => {
  it("shows a user's reference images with their message", () => {
    render(<MessageItem message={message({ content: "Make one like this", attachments: [photo] })} />);
    expect(screen.getByRole("img", { name: "product.png" })).toBeTruthy();
    expect(screen.getByText("Make one like this")).toBeTruthy();
  });

  it("shows images a tool produced, large", () => {
    const call = { id: "c1", name: "run_python", arguments: { code: "plt.savefig('chart.png')" } };
    const result = message({
      id: 2,
      role: "tool",
      content: "exit code 0\nSaved chart.png to the Library",
      tool_call_id: "c1",
      attachments: [{ id: 9, name: "chart.png", kind: "image", format: "png" }],
    });
    render(<ToolCallCard call={call} result={result} live={false} />);
    const image = screen.getByRole("img", { name: "chart.png" });
    expect(image.getAttribute("src")).toBe("/api/library/9/file");
    expect(screen.getByText("chart.png")).toBeTruthy(); // caption on large images
  });
});

describe("library shapes", () => {
  it("describes images and fonts", () => {
    expect(shapeOf({ format: "png", width: 1024, height: 768 })).toBe("1024 × 768 px");
    expect(shapeOf({ format: "ttf", family: "Cinzel", style: "Regular" })).toBe("Cinzel Regular");
  });
});

describe("image creation in the chat", () => {
  it("shows progress and the reference image while creating", () => {
    const call = { id: "c3", name: "generate_image", arguments: { prompt: "a lighthouse at dawn", reference_image: 4, size: "banner" } };
    render(<ToolCallCard call={call} live />);
    expect(screen.getByText("Create an image")).toBeTruthy();
    expect(screen.getByText("Creating… (about 40 s; high quality ≈ 1.5 min)")).toBeTruthy();
    expect(screen.getByRole("img", { name: "Reference image 4" }).getAttribute("src")).toBe("/api/library/4/file");
    expect(screen.getByText("a lighthouse at dawn")).toBeTruthy();
  });
});
