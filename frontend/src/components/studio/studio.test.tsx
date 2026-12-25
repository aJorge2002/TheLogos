import { act, cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { Runtime, Site, WorkOrder } from "../../api/types";

const mocks = vi.hoisted(() => ({
  sites: vi.fn(),
  workOrders: vi.fn(),
  buildSite: vi.fn(),
  rebuildSite: vi.fn(),
  reviseSite: vi.fn(),
  orderAction: vi.fn(),
  siteFiles: vi.fn(),
  openSiteFolder: vi.fn(),
}));
vi.mock("../../api/client", async (original) => {
  const actual = await original<typeof import("../../api/client")>();
  return { ...actual, api: { ...actual.api, ...mocks } };
});

import { folderOf } from "./BuildLog";
import { phaseStates, projectStatus, refusalReasons, toProjects, typicalBuildSeconds } from "./projects";
import { Studio } from "./Studio";

function order(overrides: Partial<WorkOrder>): WorkOrder {
  return {
    id: 1, department: "web_studio", department_label: "Web Studio", kind: "build_site", kind_label: "Build the website", prospect_id: 7,
    prospect_name: "Crumb & Co", input: {}, status: "done", progress: "", result: {}, error: null, parent_id: null, created_by: "owner", attempts: 1,
    not_before: null, conversation_id: 3, created_at: "2026-12-01T09:00:00Z", started_at: "2026-12-01T09:00:00Z", finished_at: "2026-12-01T09:08:00Z", ...overrides,
  };
}
const site: Site = {
  id: 4, prospect_id: 7, prospect_name: "Crumb & Co", slug: "crumb-and-co", folder: "C:\\Sites\\crumb-and-co", status: "ready", theme: "editorial", model: "qwen3:8b",
  content: {
    hero_headline: "Bread worth getting up for", tagline: "Fresh bread", services: [], notes: ["Assumed 'bakery' from the name."], missing: ["phone number"], category: "bakery",
    checks: [{ label: "Headings", status: "pass", detail: "One main heading" }, { label: "Contact details", status: "warn", detail: "still to add: phone number" }],
  },
  created_at: "2026-12-01T09:00:00Z", updated_at: "2026-12-01T09:08:00Z", building: null,
};
const working: Runtime = {
  models: [], memory: null, machine: { cpu: null, gpu: null }, images: { installed: true, loaded: null, generating: false, device: "GPU" },
  working: [{ id: 2, department: "web_studio", department_label: "Web Studio", kind_label: "", prospect_id: 7, prospect_name: "Crumb & Co", progress: "", started_at: null, stage: "thinking" }],
  attention: { plans: 0, follow_ups: 0, drafts: 0, orders: 0 },
};

const open = async (selected: number | null, runtime: Runtime | null = null) => {
  const props = { onSelect: vi.fn(), onOpenTranscript: vi.fn() };
  await act(async () => void render(<Studio selected={selected} runtime={runtime} {...props} />));
  return props;
};

beforeEach(() => {
  mocks.sites.mockResolvedValue([site]);
  mocks.workOrders.mockResolvedValue([order({})]);
  mocks.orderAction.mockResolvedValue({});
});
afterEach(() => {
  cleanup();
  vi.clearAllMocks();
});

describe("the brief", () => {
  it("builds from a name and what the owner knows, then opens the build", async () => {
    mocks.buildSite.mockResolvedValue(order({ id: 5, prospect_id: 12 }));
    const { onSelect } = await open(null);
    expect(screen.getByText(/Recent builds took about 8 minutes/)).toBeTruthy(); // measured, from the finished order
    fireEvent.change(screen.getByLabelText("Business name"), { target: { value: "Alder & Finch" } });
    fireEvent.change(screen.getByLabelText("Town"), { target: { value: "Harrow Vale" } });
    fireEvent.change(screen.getByLabelText("Colours"), { target: { value: "  " } });
    await act(async () => fireEvent.click(screen.getByRole("button", { name: "Build website" })));
    expect(mocks.buildSite).toHaveBeenCalledWith({ name: "Alder & Finch", location: "Harrow Vale" });
    expect(onSelect).toHaveBeenCalledWith(12);
  });

  it("takes several names, one per line", async () => {
    mocks.buildSite.mockResolvedValue(order({}));
    await open(null);
    fireEvent.change(screen.getByLabelText("Business name"), { target: { value: "Crumb & Co\nNorthside HVAC\n" } });
    await act(async () => fireEvent.click(screen.getByRole("button", { name: "Build 2 websites" })));
    expect(mocks.buildSite.mock.calls.map((c) => c[0])).toEqual([{ name: "Crumb & Co" }, { name: "Northside HVAC" }]);
  });

  it("keeps the brief when the server refuses it", async () => {
    mocks.buildSite.mockRejectedValue(new Error("Cannot reach The Logos backend."));
    await open(null);
    fireEvent.change(screen.getByLabelText("Business name"), { target: { value: "Crumb" } });
    await act(async () => fireEvent.click(screen.getByRole("button", { name: "Build website" })));
    expect(screen.getByRole("alert").textContent).toContain("Cannot reach");
    expect((screen.getByLabelText("Business name") as HTMLTextAreaElement).value).toBe("Crumb");
  });

  it("promises no build time before one was measured", async () => {
    mocks.workOrders.mockResolvedValue([]);
    mocks.sites.mockResolvedValue([]);
    await open(null);
    expect(screen.queryByText(/Recent builds took/)).toBeNull();
    expect(screen.getByText("Finished websites will be listed here.")).toBeTruthy();
  });
});

describe("a website", () => {
  it("shows the page itself at desktop and phone width, its checks and its assumptions", async () => {
    await open(7);
    const view = screen.getByRole("article", { name: "Crumb & Co" });
    expect(within(view).getByTitle(/desktop width/).getAttribute("src")).toContain("/api/company/sites/4/site/index.html");
    fireEvent.click(within(view).getByRole("button", { name: "Phone" }));
    expect(within(view).getByTitle(/phone width/)).toBeTruthy();
    expect(within(view).getByRole("link", { name: "Open website" }).getAttribute("href")).toBe("/api/company/sites/4/site/index.html");
    expect(within(view).getByText("Assumed 'bakery' from the name.")).toBeTruthy();
    expect(within(view).getByText(/still to add: phone number/)).toBeTruthy();
  });

  it("sends a change request, and rebuilds", async () => {
    mocks.reviseSite.mockResolvedValue(order({}));
    mocks.rebuildSite.mockResolvedValue(order({}));
    await open(7);
    fireEvent.change(screen.getByLabelText("Request a change"), { target: { value: "Mention the rye" } });
    await act(async () => fireEvent.click(screen.getByRole("button", { name: "Make the change" })));
    expect(mocks.reviseSite).toHaveBeenCalledWith(4, "Mention the rye");
    await act(async () => fireEvent.click(screen.getByRole("button", { name: "Rebuild" })));
    expect(mocks.rebuildSite).toHaveBeenCalledWith(4);
  });

  it("lists the files and earlier versions", async () => {
    mocks.siteFiles.mockResolvedValue({ folder: "C:\\Sites\\crumb-and-co", files: [{ path: "index.html", size_bytes: 34000, viewable: true }], versions: [{ name: "20261201-090000", has_page: true }] });
    await open(7);
    await act(async () => fireEvent.click(screen.getByRole("tab", { name: "Files" })));
    expect(screen.getByRole("link", { name: "index.html" })).toBeTruthy();
    expect(screen.getByRole("link", { name: "Open" }).getAttribute("href")).toContain("/versions/20261201-090000/index.html");
  });

  it("says so when there is no such website", async () => {
    await open(99);
    expect(screen.getByText("No website here")).toBeTruthy();
  });
});

describe("a build", () => {
  const running = order({
    id: 2, kind: "revise_site", status: "running", progress: "Rewriting the copy after a failed check: try 2 of 4", finished_at: null, input: { reason: "Mention the rye" },
    result: {
      timings: { understand: { started_at: "2026-12-01T10:00:00Z", finished_at: "2026-12-01T10:00:04Z" }, copy: { started_at: "2026-12-01T10:00:05Z" } },
      understand: { category: "bakery", certain: true, notes: [] },
      brief: { theme: "editorial", theme_label: "Warm editorial", accent: "#9a3412", accent_from: "trade", design_notes: [], sources: [] },
      copy_checks: ["hero_headline is bland ('help')"],
    },
  });

  it("shows what each phase made, what was refused, and what the model is doing now", async () => {
    mocks.workOrders.mockResolvedValue([running, order({})]);
    const { onOpenTranscript } = await open(7, working);
    expect(screen.getByText("The current website stays in place until the new version is finished.")).toBeTruthy();
    const step = screen.getAllByRole("listitem").find((li) => li.getAttribute("aria-current") === "step")!;
    expect(step.textContent).toContain("Write and check the copy");
    expect(step.textContent).toContain("try 2 of 4");
    expect(step.textContent).toContain("The model is reasoning");
    expect(step.textContent).toContain("Hero_headline is bland");
    expect(screen.getByText("Warm editorial")).toBeTruthy();
    expect(screen.getAllByText("Mention the rye").length).toBeGreaterThan(0);
    fireEvent.click(screen.getByRole("button", { name: "Read the full exchange with the model" }));
    expect(onOpenTranscript).toHaveBeenCalledWith(3);
    await act(async () => fireEvent.click(screen.getByRole("button", { name: "Cancel" })));
    expect(mocks.orderAction).toHaveBeenCalledWith(2, "cancel");
  });

  it("explains a failure, keeps the live website and offers to continue", async () => {
    mocks.workOrders.mockResolvedValue([order({ id: 3, status: "failed", error: "Photo 3 could not be made", result: { ...running.result, copy: { hero_headline: "Rye" } } }), order({})]);
    await open(7);
    expect(screen.getByRole("alert").textContent).toContain("Photo 3 could not be made");
    expect(screen.getByRole("alert").textContent).toContain("The website is unchanged");
    await act(async () => fireEvent.click(screen.getByRole("button", { name: "Try again" })));
    expect(mocks.orderAction).toHaveBeenCalledWith(3, "retry");
  });
});

describe("projects", () => {
  it("joins sites and orders by business, work in progress first", () => {
    const projects = toProjects([site], [order({}), order({ id: 9, prospect_id: 8, prospect_name: "Northside", status: "queued", finished_at: null })]);
    expect(projects.map((p) => p.name)).toEqual(["Northside", "Crumb & Co"]);
    expect(projects.map((p) => projectStatus(p).label)).toEqual(["Waiting its turn", "Ready"]);
  });

  it("reads the phases of orders made before timings were kept", () => {
    const old = order({ status: "failed", result: { understand: {}, brief: {}, copy: {}, photos: { hero: "images/hero.jpg" } } });
    expect(phaseStates(old)).toEqual({ understand: "done", brief: "done", copy: "done", photos: "stopped", page: "pending", previews: "pending", publish: "pending" });
  });

  it("tells a person what was wrong with a draft, not how the model should fix it", () => {
    const problem = "2 problems, fix all of them in one answer: (1) the copy states facts nobody gave you — promises about speed: 'promptly', in local_note: \"We come promptly.\". Rewrite every sentence that says so. (2) these service descriptions are too short: 'Fit taps' (14 words). Rewrite each of them as 2 sentences.";
    expect(refusalReasons(problem)).toEqual(["The copy states facts nobody gave you: promises about speed: 'promptly', in local_note: \"We come promptly.\"", "These service descriptions are too short: 'Fit taps' (14 words)"]);
    expect(refusalReasons("The answer contained no JSON object")).toEqual(["The answer contained no JSON object"]);
  });

  it("finds the photos of a build after later versions replaced it", () => {
    const [first, second, third] = [order({ id: 1 }), order({ id: 2, result: { swap: { version: "20261224-144445", new: [] } } }), order({ id: 3, status: "failed" })];
    const all = [third, second, first];
    expect(all.map((o) => folderOf(o, all))).toEqual([".staging/", "", "versions/20261224-144445/"]);
    expect(folderOf(first, [first, order({ id: 2 })])).toBeNull(); // replaced before this was recorded
  });

  it("measures typical time only from full builds that ran in one go", () => {
    const took = (minutes: number, extra: Partial<WorkOrder> = {}) => order({ finished_at: `2026-12-01T09:${String(minutes).padStart(2, "0")}:00Z`, ...extra });
    expect(typicalBuildSeconds([took(5), took(12), took(8), took(59, { attempts: 2 }), took(1, { kind: "revise_site" })])).toBe(480);
    expect(typicalBuildSeconds([])).toBeNull();
  });
});
