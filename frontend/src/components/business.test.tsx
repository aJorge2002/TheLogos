import { act, cleanup, fireEvent, render, screen } from "@testing-library/react";
import { useState } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { BusinessToday, Prospect } from "../api/types";

const mocks = vi.hoisted(() => ({
  businessToday: vi.fn(),
  setUpBriefing: vi.fn(),
  prospects: vi.fn(),
  prospect: vi.fn(),
  addProspect: vi.fn(),
  updateProspect: vi.fn(),
  deleteProspect: vi.fn(),
  importProspects: vi.fn(),
}));

vi.mock("../api/client", async (original) => {
  const actual = await original<typeof import("../api/client")>();
  return { ...actual, api: { ...actual.api, ...mocks } };
});

import type { BusinessTab } from "../lib/route";
import { BusinessPage } from "./Business";
import { OPEN_PLANS_EVENT } from "./ToolCallCard";

const crumb: Prospect = {
  id: 7,
  name: "Crumb Bakery",
  category: "bakery",
  location: "Leeds",
  contact: "Ana",
  email: "",
  phone: "",
  website: "",
  stage: "contacted",
  next_action: "Call Ana",
  follow_up_on: "2026-12-01",
  notes: "",
  brand_colors: "",
  personality: "",
  facts: "",
  source: "manual",
  created_at: "",
  updated_at: "",
  has_website: false,
  due: true,
  events: [{ id: 1, kind: "created", text: "Added (Found)", origin: "user", created_at: "2026-12-01T09:00:00Z" }],
};

function today(overrides: Partial<BusinessToday> = {}): BusinessToday {
  return {
    date: "2026-12-01",
    due: [crumb],
    replied: [],
    pipeline: { found: 3, site_built: 1, contacted: 1, replied: 0, won: 0, lost: 0 },
    stages: { found: "Found", site_built: "Site built", contacted: "Contacted", replied: "Replied", won: "Won", lost: "Lost" },
    total: 5,
    briefing: null,
    plans_attention: 0,
    ...overrides,
  };
}

beforeEach(() => {
  mocks.businessToday.mockResolvedValue(today());
  mocks.setUpBriefing.mockResolvedValue({});
  mocks.prospects.mockResolvedValue([crumb]);
  mocks.prospect.mockResolvedValue(crumb);
  mocks.updateProspect.mockImplementation(async (_id, changes) => ({ ...crumb, ...changes }));
  mocks.deleteProspect.mockResolvedValue(undefined);
  mocks.importProspects.mockResolvedValue({ added: 2, skipped: 1, errors: [], columns: {} });
  mocks.addProspect.mockResolvedValue({ ...crumb, id: 8 });
});
afterEach(() => {
  cleanup();
  vi.clearAllMocks();
});

/** The page as App uses it: the tab lives outside, in the address. */
function Page() {
  const [tab, setTab] = useState<BusinessTab>("today");
  return <BusinessPage tab={tab} onTab={setTab} onOpenSite={() => undefined} />;
}
const open = () => render(<Page />);

describe("Business — Today", () => {
  it("offers to set up the daily briefing and opens Plans to review it", async () => {
    const opened = vi.fn();
    window.addEventListener(OPEN_PLANS_EVENT, opened);
    open();
    const button = await screen.findByRole("button", { name: "Set up daily briefing" });
    await act(async () => {
      fireEvent.click(button);
    });
    expect(mocks.setUpBriefing).toHaveBeenCalled();
    expect(opened).toHaveBeenCalled();
    window.removeEventListener(OPEN_PLANS_EVENT, opened);
  });

  it("shows the latest briefing and the pipeline", async () => {
    mocks.businessToday.mockResolvedValue(
      today({
        briefing: {
          plan: { id: 1, schedule_text: "Weekdays at 08:00", status: "approved" } as never,
          latest: { text: "# Busy day\n\n## Top 3\n- Call Ana", at: "2026-12-01T08:01:00Z" },
        },
      }),
    );
    open();
    expect(await screen.findByRole("heading", { name: "Busy day" })).toBeTruthy();
    expect(screen.getByText("Site built")).toBeTruthy();
  });

  it("opens a prospect from the follow-ups", async () => {
    open();
    fireEvent.click(await screen.findByRole("button", { name: /Crumb Bakery/ }));
    expect(await screen.findByDisplayValue("Call Ana")).toBeTruthy();
    expect(mocks.prospect).toHaveBeenCalledWith(7);
  });
});

describe("Business — Prospects", () => {
  async function prospectsTab() {
    open();
    await act(async () => {
      fireEvent.click(screen.getByRole("tab", { name: "Prospects" }));
    });
  }

  it("filters, imports and adds", async () => {
    await prospectsTab();
    expect(await screen.findByText("Crumb Bakery")).toBeTruthy();
    await act(async () => {
      fireEvent.click(screen.getByRole("checkbox", { name: "Due" }));
      await new Promise((r) => setTimeout(r, 250));
    });
    expect(mocks.prospects).toHaveBeenLastCalledWith({ q: "", stage: undefined, due: true, without_website: false });
    const file = new File(["name,city\nRise,York\n"], "leads.csv", { type: "text/csv" });
    await act(async () => {
      fireEvent.change(screen.getByLabelText("CSV file"), { target: { files: [file] } });
    });
    expect(mocks.importProspects).toHaveBeenCalledWith("name,city\nRise,York\n");
    expect(screen.getByRole("status").textContent).toContain("Imported 2");
    fireEvent.click(screen.getByRole("button", { name: "Add prospect" }));
    fireEvent.change(screen.getByLabelText("name"), { target: { value: "Oven" } });
    await act(async () => {
      fireEvent.click(screen.getByRole("button", { name: "Add" }));
    });
    expect(mocks.addProspect).toHaveBeenCalledWith({ name: "Oven", category: "", location: "", website: "" });
  });

  it("saves only what changed, adds notes, and asks twice before deleting", async () => {
    await prospectsTab();
    fireEvent.click(await screen.findByRole("button", { name: "Crumb Bakery" }));
    fireEvent.change(await screen.findByLabelText("Stage"), { target: { value: "replied" } });
    await act(async () => {
      fireEvent.click(screen.getByRole("button", { name: "Save changes" }));
    });
    expect(mocks.updateProspect).toHaveBeenCalledWith(7, { stage: "replied" });
    fireEvent.change(screen.getByLabelText("New note"), { target: { value: "She wants a menu page" } });
    await act(async () => {
      fireEvent.click(screen.getByRole("button", { name: "Add note" }));
    });
    expect(mocks.updateProspect).toHaveBeenLastCalledWith(7, { note: "She wants a menu page" });
    fireEvent.click(screen.getByRole("button", { name: "Delete" }));
    expect(mocks.deleteProspect).not.toHaveBeenCalled();
    await act(async () => {
      fireEvent.click(screen.getByRole("button", { name: "Delete permanently" }));
    });
    expect(mocks.deleteProspect).toHaveBeenCalledWith(7);
  });

  it("records what the owner knows for the website: colours, personality, facts", async () => {
    await prospectsTab();
    fireEvent.click(await screen.findByRole("button", { name: "Crumb Bakery" }));
    fireEvent.change(await screen.findByLabelText("Colours (for their website)"), { target: { value: "cream and brown" } });
    fireEvent.change(screen.getByLabelText("Personality (how their website should sound)"), { target: { value: "warm, family bakery" } });
    fireEvent.change(screen.getByLabelText("Facts their website may state"), { target: { value: "Baking in Leeds since 2004" } });
    await act(async () => {
      fireEvent.click(screen.getByRole("button", { name: "Save changes" }));
    });
    expect(mocks.updateProspect).toHaveBeenCalledWith(7, { brand_colors: "cream and brown", personality: "warm, family bakery", facts: "Baking in Leeds since 2004" });
  });
});
