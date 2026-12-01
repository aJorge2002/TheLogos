import { act, cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { Approval, Plan } from "../api/types";

const mocks = vi.hoisted(() => ({
  plans: vi.fn(),
  approvals: vi.fn(),
  planAction: vi.fn(),
  editPlan: vi.fn(),
  deletePlan: vi.fn(),
  decideApproval: vi.fn(),
  models: vi.fn(),
}));

vi.mock("../api/client", async (original) => {
  const actual = await original<typeof import("../api/client")>();
  return { ...actual, api: { ...actual.api, ...mocks } };
});

import { PlansDialog, needsAttention } from "./PlansDialog";

function plan(overrides: Partial<Plan>): Plan {
  return {
    id: 1,
    title: "Daily briefing",
    goal: "Start each day informed",
    status: "proposed",
    schedule: { every: "weekday", at: "07:30" },
    schedule_text: "Weekdays at 07:30",
    next_run_at: null,
    runs: 0,
    last_run_at: null,
    origin_conversation_id: 3,
    conversation_id: null,
    provider: null,
    model: null,
    error: null,
    created_at: "",
    updated_at: "",
    steps: [
      { id: 1, ordinal: 1, title: "Check notes", instruction: "Search open tasks", status: "pending", result: null, error: null, started_at: null, finished_at: null },
      { id: 2, ordinal: 2, title: "Write briefing", instruction: "Write the note", status: "pending", result: null, error: null, started_at: null, finished_at: null },
    ],
    ...overrides,
  };
}

beforeEach(() => {
  mocks.approvals.mockResolvedValue([]);
  mocks.planAction.mockResolvedValue({});
  mocks.editPlan.mockResolvedValue({});
  mocks.deletePlan.mockResolvedValue(undefined);
  mocks.decideApproval.mockResolvedValue({});
  mocks.models.mockResolvedValue({
    status: "ok",
    errors: [],
    models: [{ id: "ollama/gpt-oss:20b", name: "gpt-oss:20b", provider: "ollama", provider_label: "Ollama", local: true, details: {} }],
  });
});
afterEach(() => {
  cleanup();
  vi.clearAllMocks();
});

const open = () => render(<PlansDialog onClose={() => undefined} onOpenConversation={() => undefined} />);

describe("PlansDialog", () => {
  it("approves a proposed plan", async () => {
    mocks.plans.mockResolvedValue([plan({})]);
    open();
    expect(await screen.findByText("Waiting for your review")).toBeTruthy();
    expect(screen.getByText(/Weekdays at 07:30/)).toBeTruthy();
    await act(async () => {
      fireEvent.click(screen.getByRole("button", { name: "Approve schedule" }));
    });
    expect(mocks.planAction).toHaveBeenCalledWith(1, "approve");
  });

  it("answers an approval a running plan is waiting for", async () => {
    mocks.plans.mockResolvedValue([plan({ status: "waiting", conversation_id: 9 })]);
    const approval = { id: "a1", tool: "write_note", arguments: { path: "Briefings/today.md" }, risk: "write", reason: "Writing needs your approval", tool_call_id: "c1", conversation_id: 9, kind: "rule", created_at: "", expires_at: "" } as Approval;
    mocks.approvals.mockResolvedValue([approval, { ...approval, id: "other", conversation_id: 4 }]);
    open();
    const request = await screen.findByRole("group", { name: "Approval request" });
    expect(within(request).getByText("write_note")).toBeTruthy();
    expect(screen.getAllByRole("group", { name: "Approval request" })).toHaveLength(1); // only this plan's
    await act(async () => {
      fireEvent.click(within(request).getByRole("button", { name: "Allow once" }));
    });
    expect(mocks.decideApproval).toHaveBeenCalledWith("a1", true);
  });

  it("asks twice before deleting", async () => {
    mocks.plans.mockResolvedValue([plan({ status: "done", schedule: null, schedule_text: "Once" })]);
    open();
    fireEvent.click(await screen.findByRole("button", { name: "Delete" }));
    expect(mocks.deletePlan).not.toHaveBeenCalled();
    expect(screen.getByText("Delete this plan permanently?")).toBeTruthy();
    await act(async () => {
      fireEvent.click(screen.getByRole("button", { name: "Delete permanently" }));
    });
    expect(mocks.deletePlan).toHaveBeenCalledWith(1);
  });

  it("edits a proposal before approving it", async () => {
    mocks.plans.mockResolvedValue([plan({})]);
    open();
    fireEvent.click(await screen.findByRole("button", { name: "Edit" }));
    fireEvent.change(screen.getByLabelText("Step 2 title"), { target: { value: "Write the morning note" } });
    fireEvent.change(screen.getByLabelText("Schedule"), { target: { value: "daily 08:00" } });
    await screen.findByRole("option", { name: "gpt-oss:20b" });
    fireEvent.change(screen.getByLabelText("Model"), { target: { value: "ollama/gpt-oss:20b" } });
    await act(async () => {
      fireEvent.click(screen.getByRole("button", { name: "Save plan" }));
    });
    expect(mocks.editPlan).toHaveBeenCalledWith(1, {
      title: "Daily briefing",
      goal: "Start each day informed",
      schedule: "daily 08:00",
      provider: "ollama",
      model: "gpt-oss:20b",
      steps: [
        { title: "Check notes", instruction: "Search open tasks" },
        { title: "Write the morning note", instruction: "Write the note" },
      ],
    });
  });

  it("counts the plans that need the user", () => {
    expect(needsAttention([plan({}), plan({ status: "waiting" }), plan({ status: "running" }), plan({ status: "done" })])).toBe(2);
  });
});
