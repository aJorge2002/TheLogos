import { act, cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { Brand } from "../api/types";

const mocks = vi.hoisted(() => ({
  brand: vi.fn(),
  saveBrand: vi.fn(),
  brandFonts: vi.fn(),
  library: vi.fn(),
}));

vi.mock("../api/client", async (original) => {
  const actual = await original<typeof import("../api/client")>();
  return { ...actual, api: { ...actual.api, ...mocks } };
});

import { BrandPanel } from "./BrandPanel";

const brand: Brand = {
  name: "Logos Coffee",
  tagline: "",
  primary: "#111111",
  secondary: "#242424",
  accent: "#B49B6A",
  text: "#FFFFFF",
  heading_font: { library_id: null, system_file: "georgiab.ttf" },
  body_font: { library_id: null, system_file: "segoeui.ttf" },
  logo: null,
};

beforeEach(() => {
  mocks.brand.mockResolvedValue(brand);
  mocks.saveBrand.mockImplementation(async (b: Brand) => b);
  mocks.brandFonts.mockResolvedValue({
    system: [
      { file: "georgiab.ttf", family: "Georgia", style: "Bold" },
      { file: "palab.ttf", family: "Palatino Linotype", style: "Bold" },
      { file: "segoeui.ttf", family: "Segoe UI", style: "Regular" },
    ],
    library: [{ library_id: 12, name: "Cinzel.ttf", family: "Cinzel", style: "Regular" }],
    formats: { instagram_post: "1080×1080" },
  });
  mocks.library.mockResolvedValue({
    items: [
      { id: 5, name: "logo.png", kind: "image", format: "png", profile: {}, origin: "upload", meta: null },
      { id: 6, name: "sales.csv", kind: "dataset", format: "csv", profile: {}, origin: "upload", meta: null },
    ],
    total_bytes: 0,
    max_bytes: 1,
    formats: [],
    folder: "",
  });
});
afterEach(() => {
  cleanup();
  vi.clearAllMocks();
});

describe("BrandPanel", () => {
  it("edits and saves the brand kit", async () => {
    render(<BrandPanel />);
    fireEvent.change(await screen.findByLabelText("Tagline"), { target: { value: "Mornings, perfected" } });
    fireEvent.change(screen.getByLabelText("Accent hex"), { target: { value: "#C0645A" } });
    fireEvent.change(screen.getByLabelText("Headlines"), { target: { value: "lib:12" } });
    fireEvent.click(screen.getByRole("radio", { name: "logo.png" }));
    await act(async () => {
      fireEvent.click(screen.getByRole("button", { name: "Save brand" }));
    });
    expect(mocks.saveBrand).toHaveBeenCalledWith({
      ...brand,
      tagline: "Mornings, perfected",
      accent: "#C0645A",
      heading_font: { library_id: 12, system_file: null },
      logo: 5,
    });
    expect(screen.getByText("Saved.")).toBeTruthy();
  });

  it("offers only images as logos, and library fonts first", async () => {
    render(<BrandPanel />);
    await screen.findByLabelText("Tagline");
    expect(screen.queryByRole("radio", { name: "sales.csv" })).toBeNull();
    const options = [...(screen.getByLabelText("Headlines") as HTMLSelectElement).options].map((o) => o.textContent);
    expect(options[0]).toBe("Cinzel Regular");
  });

  it("previews the brand", async () => {
    render(<BrandPanel />);
    expect(await screen.findByText("Logos Coffee", { selector: "p" })).toBeTruthy();
    expect(screen.getByText("Call to action")).toBeTruthy();
  });
});
