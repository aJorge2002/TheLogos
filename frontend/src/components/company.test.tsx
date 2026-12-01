import { act, cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { CompanyFloor, OutreachDraft, Site, WorkOrder } from "../api/types";

const mocks = vi.hoisted(() => ({
  companyFloor: vi.fn(),
  approvals: vi.fn(),
  orderAction: vi.fn(),
  decideApproval: vi.fn(),
  sites: vi.fn(),
  workOrders: vi.fn(),
  buildSite: vi.fn(),
  rebuildSite: vi.fn(),
  openSiteFolder: vi.fn(),
  drafts: vi.fn(),
  editDraft: vi.fn(),
  draftAction: vi.fn(),
  companySettings: vi.fn(),
  saveCompanySettings: vi.fn(),
  models: vi.fn(),
  prospects: vi.fn(),
  assignWork: vi.fn(),
  importProspects: vi.fn(),
}));

vi.mock("../api/client", async (original) => {
  const actual = await original<typeof import("../api/client")>();
  return { ...actual, api: { ...actual.api, ...mocks } };
});

import { BusinessPage } from "./Business";
import { CompanySettings, Floor, Outreach, WebStudio } from "./Company";

const counts = { queued: 0, running: 0, waiting_owner: 0, done: 0, failed: 0, cancelled: 0 };

function order(overrides: Partial<WorkOrder>): WorkOrder {
  return {
    id: 1,
    department: "web_studio",
    department_label: "Web Studio",
    kind: "build_site",
    kind_label: "Build the website",
    prospect_id: 7,
    prospect_name: "Crumb & Co",
    input: {},
    status: "running",
    progress: "Photos 2 of 4",
    result: {},
    error: null,
    parent_id: null,
    created_by: "owner",
    attempts: 1,
    not_before: null,
    conversation_id: 3,
    created_at: "2026-12-01T09:00:00Z",
    started_at: "2026-12-01T09:00:00Z",
    finished_at: null,
    ...overrides,
  };
}

function floor(orders: WorkOrder[]): CompanyFloor {
  return {
    running: true,
    departments: (["director", "sales", "web_studio", "outreach"] as const).map((key) => ({
      key,
      label: { director: "Director", sales: "Sales", web_studio: "Web Studio", outreach: "Outreach" }[key],
      counts,
      working_on: null,
      auto_handoff: true,
    })),
    orders,
    waiting_owner: orders.filter((o) => o.status === "waiting_owner"),
    failed: orders.filter((o) => o.status === "failed"),
    stuck: [],
    drafts_waiting: 0,
    kinds: { director: {}, sales: {}, web_studio: {}, outreach: {} },
    labels: { director: "Director", sales: "Sales", web_studio: "Web Studio", outreach: "Outreach" },
  };
}

const site: Site = {
  id: 4,
  prospect_id: 7,
  prospect_name: "Crumb & Co",
  slug: "crumb-and-co",
  folder: "C:\\Sites\\crumb-and-co",
  status: "ready",
  theme: "editorial",
  model: "qwen3:8b",
  content: {
    hero_headline: "Bread worth getting up for",
    tagline: "Fresh bread",
    services: [],
    notes: ["Assumed 'bakery' from the name."],
    missing: ["phone number"],
    category: "bakery",
    previews: { desktop: "preview.png", mobile: "preview-mobile.png" },
  },
  created_at: "2026-12-01T09:00:00Z",
  updated_at: "2026-12-01T09:05:00Z",
  building: null,
};

const draft: OutreachDraft = {
  id: 9,
  prospect_id: 7,
  prospect_name: "Crumb & Co",
  prospect_email: "",
  site_id: 4,
  order_id: 2,
  kind: "first",
  subject: "A website for Crumb & Co",
  body: "Hi,\n\nI built you a site.\n\n--\nAdrian\nReply 'no thanks' and I won't contact you again.",
  status: "draft",
  created_at: "2026-12-01T09:06:00Z",
  updated_at: "2026-12-01T09:06:00Z",
  sent_at: null,
};

beforeEach(() => {
  mocks.approvals.mockResolvedValue([]);
  mocks.orderAction.mockResolvedValue({});
  mocks.workOrders.mockResolvedValue([]);
  mocks.sites.mockResolvedValue([site]);
  mocks.drafts.mockResolvedValue([draft]);
  mocks.models.mockResolvedValue({ status: "ok", models: [], errors: [] });
});

afterEach(() => {
  cleanup();
  vi.clearAllMocks();
});

describe("Floor", () => {
  it("shows each department with live progress, handoffs and retry", async () => {
    const parent = order({ id: 1, status: "done", progress: "Site ready" });
    const child = order({ id: 2, department: "outreach", department_label: "Outreach", kind: "draft_email", kind_label: "Draft the outreach email", parent_id: 1, status: "waiting_owner", progress: "Draft waiting for your review", created_by: "agent" });
    const failed = order({ id: 3, prospect_name: "Northside HVAC", status: "failed", error: "Photo 3 could not be made", progress: "" });
    const working = order({ id: 4, prospect_name: "Bright Spark" });
    mocks.companyFloor.mockResolvedValue(floor([parent, child, failed, working]));
    const onOpenTab = vi.fn();
    render(<Floor onOpenTab={onOpenTab} />);

    for (const name of ["Director", "Sales", "Web Studio", "Outreach"]) expect(await screen.findByRole("region", { name })).toBeTruthy();
    expect(screen.getByText("Web Studio · Bright Spark · Photos 2 of 4")).toBeTruthy();
    expect(screen.getByText("← from Web Studio")).toBeTruthy();
    expect(screen.getByText("→ Outreach")).toBeTruthy();
    expect(screen.getByText("Photo 3 could not be made")).toBeTruthy();

    await act(async () => fireEvent.click(screen.getByRole("button", { name: "Retry" })));
    expect(mocks.orderAction).toHaveBeenCalledWith(3, "retry");
    fireEvent.click(screen.getAllByRole("button", { name: "Review draft" })[0]);
    expect(onOpenTab).toHaveBeenCalledWith("outreach");
  });

  it("answers a department's approval from the card", async () => {
    mocks.companyFloor.mockResolvedValue(floor([order({ status: "waiting_owner", conversation_id: 3, department: "sales", department_label: "Sales" })]));
    mocks.approvals.mockResolvedValue([
      { id: "a1", tool: "update_prospect", arguments: {}, risk: "write", reason: "Asks first", tool_call_id: "c", conversation_id: 3, kind: "rule", created_at: "", expires_at: "" },
    ]);
    mocks.decideApproval.mockResolvedValue({});
    render(<Floor onOpenTab={vi.fn()} />);
    const request = await screen.findByRole("group", { name: "Approval request" });
    await act(async () => fireEvent.click(within(request).getByRole("button", { name: "Approve" })));
    expect(mocks.decideApproval).toHaveBeenCalledWith("a1", true);
  });
});

describe("Web Studio", () => {
  it("builds from business names, one per line", async () => {
    mocks.buildSite.mockResolvedValue(order({}));
    render(<WebStudio />);
    fireEvent.change(screen.getByLabelText("Business name"), { target: { value: "Crumb & Co\nNorthside HVAC\n" } });
    await act(async () => fireEvent.click(screen.getByRole("button", { name: "Build" })));
    expect(mocks.buildSite.mock.calls.map((c) => c[0])).toEqual(["Crumb & Co", "Northside HVAC"]);
    expect(screen.getByRole("status").textContent).toContain("2 sites");
  });

  it("shows finished sites with their preview, assumptions and what is missing", async () => {
    mocks.rebuildSite.mockResolvedValue(order({}));
    render(<WebStudio />);
    const card = await screen.findByRole("article", { name: "Crumb & Co" });
    expect(within(card).getByRole("img").getAttribute("src")).toContain("/api/company/sites/4/site/preview.png");
    expect(within(card).getByRole("link", { name: "Open site" }).getAttribute("href")).toBe("/api/company/sites/4/site/index.html");
    expect(within(card).getByText("Assumed 'bakery' from the name.")).toBeTruthy();
    expect(within(card).getByText("Missing: phone number")).toBeTruthy();
    await act(async () => fireEvent.click(within(card).getByRole("button", { name: "Rebuild" })));
    expect(mocks.rebuildSite).toHaveBeenCalledWith(4);
  });
});

describe("Outreach", () => {
  it("approves, then marks sent; edits must be saved first", async () => {
    mocks.draftAction.mockResolvedValue({ ...draft, status: "approved" });
    mocks.editDraft.mockResolvedValue(draft);
    render(<Outreach />);
    const card = await screen.findByRole("article", { name: "Draft for Crumb & Co" });
    expect(within(card).getByText(/no email address yet/)).toBeTruthy();
    fireEvent.change(within(card).getByLabelText("Subject"), { target: { value: "Your new website" } });
    expect(within(card).queryByRole("button", { name: "Approve" })).toBeNull();
    await act(async () => fireEvent.click(within(card).getByRole("button", { name: "Save changes" })));
    expect(mocks.editDraft).toHaveBeenCalledWith(9, { subject: "Your new website", body: draft.body });

    cleanup();
    render(<Outreach />);
    const approve = await screen.findByRole("button", { name: "Approve" });
    await act(async () => fireEvent.click(approve));
    expect(mocks.draftAction).toHaveBeenCalledWith(9, "approve");

    cleanup();
    mocks.drafts.mockResolvedValue([{ ...draft, status: "approved" }]);
    render(<Outreach />);
    const markSent = await screen.findByRole("button", { name: "Mark sent" });
    await act(async () => fireEvent.click(markSent));
    expect(mocks.draftAction).toHaveBeenCalledWith(9, "sent");
  });

  it("asks before discarding", async () => {
    mocks.draftAction.mockResolvedValue({ ...draft, status: "discarded" });
    render(<Outreach />);
    fireEvent.click(await screen.findByRole("button", { name: "Discard" }));
    expect(mocks.draftAction).not.toHaveBeenCalled();
    await act(async () => fireEvent.click(screen.getAllByRole("button", { name: "Discard" }).at(-1)!));
    expect(mocks.draftAction).toHaveBeenCalledWith(9, "discard");
  });
});

describe("Settings and Prospects", () => {
  it("saves the agency profile", async () => {
    const values = {
      owner_name: "",
      agency_name: "",
      reply_email: "",
      postal_address: "",
      offer: "Offer",
      follow_up_days: 7,
      auto_handoff: { director: true, sales: true, web_studio: true, outreach: true },
      models: { director: null, sales: null, web_studio: null, outreach: null },
      websites_dir: "C:\\Users\\me\\Documents\\Logos Websites",
    };
    mocks.companySettings.mockResolvedValue(values);
    mocks.saveCompanySettings.mockImplementation(async (v) => v);
    render(<CompanySettings />);
    fireEvent.change(await screen.findByLabelText("Postal address"), { target: { value: "1 High St" } });
    expect(screen.getByText("C:\\Users\\me\\Documents\\Logos Websites")).toBeTruthy();
    await act(async () => fireEvent.click(screen.getByRole("button", { name: "Save" })));
    expect(mocks.saveCompanySettings.mock.calls[0][0].postal_address).toBe("1 High St");
  });

  it("adds a pasted list, then builds sites for the new businesses", async () => {
    mocks.prospects.mockResolvedValue([]);
    mocks.importProspects.mockResolvedValue({ added: 2, skipped: 0, errors: [], columns: {}, ids: [11, 12] });
    mocks.assignWork.mockResolvedValue([order({}), order({ id: 2 })]);
    render(<BusinessPage onClose={vi.fn()} initialTab="prospects" />);
    fireEvent.click(await screen.findByRole("button", { name: "Paste a list" }));
    const table = ["| Company | Area | Phone |", "|---|---|---|", "| Southern Air | Loxahatchee | 561-743-3480 |"].join("\n");
    fireEvent.change(screen.getByLabelText("Paste a list of businesses"), { target: { value: table } });
    await act(async () => fireEvent.click(screen.getByRole("button", { name: "Add businesses" })));
    expect(mocks.importProspects).toHaveBeenCalledWith(table);
    await act(async () => fireEvent.click(screen.getByRole("button", { name: "Build sites for these 2" })));
    expect(mocks.assignWork).toHaveBeenCalledWith("web_studio", "build_site", [11, 12]);
  });

  it("builds sites for selected prospects", async () => {
    mocks.prospects.mockResolvedValue([
      { id: 7, name: "Crumb & Co", category: "", location: "", contact: "", email: "", phone: "", website: "", stage: "found", next_action: "", follow_up_on: null, notes: "", source: "", created_at: "", updated_at: "", has_website: false, due: false },
    ]);
    mocks.assignWork.mockResolvedValue([order({})]);
    render(<BusinessPage onClose={vi.fn()} initialTab="prospects" />);
    fireEvent.click(await screen.findByLabelText("Select Crumb & Co"));
    await act(async () => fireEvent.click(screen.getByRole("button", { name: "Build sites" })));
    expect(mocks.assignWork).toHaveBeenCalledWith("web_studio", "build_site", [7]);
  });
});
