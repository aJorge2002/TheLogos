import { act, cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { LibraryItem, LibraryListing } from "../api/types";

const mocks = vi.hoisted(() => ({
  library: vi.fn(),
  deleteLibraryItem: vi.fn(),
  uploadToLibrary: vi.fn(),
}));

vi.mock("../api/client", async (original) => {
  const actual = await original<typeof import("../api/client")>();
  return { ...actual, api: { ...actual.api, ...mocks } };
});

import { LibraryPanel, shapeOf } from "./LibraryPanel";

const dataset: LibraryItem = {
  id: 1,
  name: "sales.csv",
  stored_name: "abc-sales.csv",
  kind: "dataset",
  format: "csv",
  size_bytes: 2048,
  sha256: "x",
  origin: "upload",
  meta: null,
  created_at: "2026-12-01T10:00:00Z",
  path: "C:\\Logos\\data\\library\\abc-sales.csv",
  profile: {
    format: "csv",
    rows: 120,
    column_count: 2,
    encoding: "utf-8",
    columns: [
      { name: "month", type: "text", missing: 0, examples: ["2026-01", "2026-02"] },
      { name: "revenue", type: "number", missing: 1, examples: ["10.5"], min: 3, max: 99.5, mean: 41.2 },
    ],
    preview: [
      ["2026-01", "10.5"],
      ["2026-02", "99.5"],
    ],
  },
};

const document: LibraryItem = {
  ...dataset,
  id: 2,
  name: "meditations.pdf",
  stored_name: "def-meditations.pdf",
  kind: "document",
  format: "pdf",
  path: "C:\\Logos\\data\\library\\def-meditations.pdf",
  profile: { format: "pdf", pages: 12, title: "Meditations", preview: "Book One" },
};

function listing(items: LibraryItem[]): LibraryListing {
  return {
    items,
    total_bytes: items.reduce((sum, i) => sum + i.size_bytes, 0),
    max_bytes: 50 * 1024 * 1024,
    formats: [".csv", ".pdf"],
    folder: "C:\\Logos\\data\\library",
  };
}

beforeEach(() => {
  mocks.library.mockResolvedValue(listing([dataset, document]));
  mocks.deleteLibraryItem.mockResolvedValue(undefined);
});
afterEach(() => {
  cleanup();
  vi.clearAllMocks();
});

describe("shapeOf", () => {
  it("describes each kind of item", () => {
    expect(shapeOf(dataset.profile)).toBe("120 rows × 2 columns");
    expect(shapeOf(document.profile)).toBe("12 pages");
    expect(shapeOf({ format: "markdown", words: 1500 })).toBe("1,500 words");
    expect(shapeOf({ format: "json", structure: "object", keys: ["a", "b"] })).toBe("JSON object · 2 keys");
  });
});

describe("LibraryPanel", () => {
  it("lists everything with counts and filters by kind and name", async () => {
    render(<LibraryPanel />);
    expect(await screen.findByText("sales.csv")).toBeTruthy();
    expect(screen.getByText("meditations.pdf")).toBeTruthy();
    expect(screen.getByText(/2 scrolls/)).toBeTruthy();

    fireEvent.click(screen.getByRole("button", { name: "Documents (1)" }));
    expect(screen.queryByText("sales.csv")).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "All (2)" }));
    fireEvent.change(screen.getByLabelText("Search the library"), { target: { value: "sal" } });
    expect(screen.queryByText("meditations.pdf")).toBeNull();
    expect(screen.getByText("sales.csv")).toBeTruthy();
  });

  it("shows a data set's columns, statistics and first rows", async () => {
    render(<LibraryPanel />);
    fireEvent.click(await screen.findByText("sales.csv"));
    expect(screen.getByRole("heading", { name: "sales.csv" })).toBeTruthy();
    expect(screen.getByText("3 – 99.5 · mean 41.2")).toBeTruthy();
    expect(screen.getAllByText("2026-01").length).toBeGreaterThan(0);
    expect(screen.getByText(dataset.path)).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Library" }));
    expect(screen.getByText("meditations.pdf")).toBeTruthy();
  });

  it("uploads chosen files and reports duplicates and refusals", async () => {
    mocks.uploadToLibrary
      .mockResolvedValueOnce({ item: dataset, duplicate: false })
      .mockResolvedValueOnce({ item: dataset, duplicate: true })
      .mockRejectedValueOnce(new Error("'virus.exe' is not supported."));
    render(<LibraryPanel />);
    await screen.findByText("sales.csv");
    const files = [new File(["a"], "new.csv"), new File(["a"], "again.csv"), new File(["x"], "virus.exe")];
    await act(async () => {
      fireEvent.change(screen.getByLabelText("Files to add to the library"), { target: { files } });
    });
    await waitFor(() => expect(mocks.uploadToLibrary).toHaveBeenCalledTimes(3));
    expect(await screen.findByText("Added")).toBeTruthy();
    expect(screen.getByText("Already there")).toBeTruthy();
    expect(screen.getByText("'virus.exe' is not supported.")).toBeTruthy();
  });

  it("deletes only after confirmation", async () => {
    render(<LibraryPanel />);
    await screen.findByText("sales.csv");
    fireEvent.click(screen.getByRole("button", { name: "Delete sales.csv" }));
    expect(screen.getByText(/will be permanently deleted/)).toBeTruthy();
    expect(mocks.deleteLibraryItem).not.toHaveBeenCalled();
    await act(async () => {
      fireEvent.click(screen.getByRole("button", { name: "Delete permanently" }));
    });
    expect(mocks.deleteLibraryItem).toHaveBeenCalledWith(1);
  });

  it("welcomes an empty library", async () => {
    mocks.library.mockResolvedValue(listing([]));
    render(<LibraryPanel />);
    expect(await screen.findByText(/The shelves are empty/)).toBeTruthy();
  });
});
