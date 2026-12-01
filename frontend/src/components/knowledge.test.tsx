import { act, cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { Citation, KnowledgeStatus } from "../api/types";

const mocks = vi.hoisted(() => ({
  knowledge: vi.fn(),
  detectedVaults: vi.fn(),
  memories: vi.fn(),
  saveKnowledgeSettings: vi.fn(),
  syncKnowledge: vi.fn(),
  addMemory: vi.fn(),
  deleteMemory: vi.fn(),
  searchKnowledge: vi.fn(),
}));

vi.mock("../api/client", async (original) => {
  const actual = await original<typeof import("../api/client")>();
  return { ...actual, api: { ...actual.api, ...mocks } };
});

import { KnowledgePanel } from "./KnowledgePanel";
import { Sources } from "./MessageItem";

const status: KnowledgeStatus = {
  model: "qwen3-embedding:0.6b",
  library_documents: 2,
  vault_notes: 55,
  passages: 140,
  memories: 1,
  syncing: false,
  last_sync: null,
  vaults: [],
  auto: true,
};

beforeEach(() => {
  mocks.knowledge.mockResolvedValue(status);
  mocks.detectedVaults.mockResolvedValue([
    { name: "Second Brain", path: "C:\\Second Brain" },
    { name: "Solwise V4", path: "C:\\Users\\ajorg\\Solwise V4" },
  ]);
  mocks.memories.mockResolvedValue([{ id: 1, text: "The business is called Solwise", origin: "model", created_at: "", updated_at: "" }]);
  mocks.saveKnowledgeSettings.mockImplementation(async (v) => v);
  mocks.addMemory.mockResolvedValue({});
  mocks.deleteMemory.mockResolvedValue(undefined);
});
afterEach(() => {
  cleanup();
  vi.clearAllMocks();
});

describe("Sources", () => {
  it("links Library documents and opens notes in Obsidian", () => {
    const citations: Citation[] = [
      { n: 1, kind: "vault", vault: "Second Brain", ref: "Projects/Bakery.md", title: "Bakery", heading: "Budget", url: "obsidian://open?vault=Second%20Brain&file=Projects/Bakery.md", where: "" },
      { n: 2, kind: "library", vault: null, ref: "4", title: "pricing.pdf", heading: "", url: "/api/library/4/file", where: "" },
    ];
    render(<Sources citations={citations} />);
    const note = screen.getByRole("link", { name: "Bakery" });
    expect(note.getAttribute("href")).toBe("obsidian://open?vault=Second%20Brain&file=Projects/Bakery.md");
    expect(note.getAttribute("target")).toBeNull();
    expect(screen.getByRole("link", { name: "pricing.pdf" }).getAttribute("target")).toBe("_blank");
    expect(screen.getByText("[2]")).toBeTruthy();
  });
});

describe("KnowledgePanel", () => {
  it("shows the index and connects a vault Obsidian already knows", async () => {
    render(<KnowledgePanel />);
    expect(await screen.findByText("140")).toBeTruthy();
    await act(async () => {
      fireEvent.click(screen.getByRole("button", { name: "Connect Second Brain" }));
    });
    expect(mocks.saveKnowledgeSettings).toHaveBeenCalledWith({
      vaults: [{ name: "Second Brain", path: "C:\\Second Brain", write: false }],
      auto: true,
    });
  });

  it("turns on writing for a connected vault only when asked", async () => {
    mocks.knowledge.mockResolvedValue({ ...status, vaults: [{ name: "Second Brain", path: "C:\\Second Brain", write: false }] });
    render(<KnowledgePanel />);
    const box = await screen.findByRole("checkbox", { name: /May write notes/ });
    expect((box as HTMLInputElement).checked).toBe(false);
    await act(async () => {
      fireEvent.click(box);
    });
    expect(mocks.saveKnowledgeSettings).toHaveBeenCalledWith({
      vaults: [{ name: "Second Brain", path: "C:\\Second Brain", write: true }],
      auto: true,
    });
  });

  it("adds and forgets memories", async () => {
    render(<KnowledgePanel />);
    expect(await screen.findByText("The business is called Solwise")).toBeTruthy();
    expect(screen.getByText("(suggested in a chat)")).toBeTruthy();
    fireEvent.change(screen.getByLabelText("New memory"), { target: { value: "Prices include VAT" } });
    await act(async () => {
      fireEvent.click(screen.getByRole("button", { name: "Remember" }));
    });
    expect(mocks.addMemory).toHaveBeenCalledWith("Prices include VAT");
    await act(async () => {
      fireEvent.click(screen.getByRole("button", { name: "Forget: The business is called Solwise" }));
    });
    expect(mocks.deleteMemory).toHaveBeenCalledWith(1);
  });

  it("reports indexing problems", async () => {
    mocks.syncKnowledge.mockResolvedValue({ added: 0, updated: 0, removed: 0, passages: 0, error: "Ollama is not running", at: 0, seconds: 0 });
    render(<KnowledgePanel />);
    await screen.findByText("140");
    await act(async () => {
      fireEvent.click(screen.getByRole("button", { name: "Sync now" }));
    });
    expect(screen.getByRole("status").textContent).toContain("Ollama is not running");
  });
});
