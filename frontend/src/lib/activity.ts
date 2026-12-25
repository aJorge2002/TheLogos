import type { Approval, Message } from "../api/types";

/** What a reply in progress is doing, read from what has actually arrived. */
export interface Activity {
  phase: "loading" | "reading" | "thinking" | "tools" | "approval" | "answering";
  label: string;
  /** When this phase's message began. */
  since: string;
  /** Which step of the work this is, once there is more than one. */
  step: number | null;
}

const TITLES: Record<string, string> = {
  current_time: "Check the time",
  list_directory: "List a folder",
  read_file: "Read a file",
  write_file: "Write a file",
  run_python: "Run Python",
  run_command: "Run a command",
  generate_image: "Create an image",
  compose_marketing: "Compose a marketing image",
  library_catalog: "Check the library",
  search_knowledge: "Search your knowledge",
  remember: "Remember",
  list_notes: "List notes",
  read_note: "Read a note",
  write_note: "Write a note",
  propose_plan: "Propose a plan",
  assign_work: "Give work to the departments",
  company_status: "Check the departments",
  find_prospects: "Look up prospects",
  add_prospect: "Add a prospect",
  update_prospect: "Update a prospect",
  more_tools: "Get more tools",
};

export const toolTitle = (name: string): string => TITLES[name] ?? name;

export function activityOf(messages: Message[], approvals: Record<string, Approval>, modelReady: boolean | null): Activity | null {
  const asked = messages.findLastIndex((m) => m.role === "user");
  const turn = messages.slice(asked + 1);
  const reply = turn.findLast((m) => m.role === "assistant");
  if (!reply) return null;
  const steps = turn.filter((m) => m.role === "assistant").length;
  const at = { since: reply.created_at, step: steps > 1 ? steps : null };

  const answered = new Set(turn.filter((m) => m.role === "tool").map((m) => m.tool_call_id));
  const open = (reply.tool_calls ?? []).filter((c) => !answered.has(c.id));
  if (open.some((c) => approvals[c.id])) return { phase: "approval", label: "Waiting for your approval", ...at };
  if (open.length > 0) return { phase: "tools", label: open.length === 1 ? toolTitle(open[0]!.name) : `Running ${open.length} tools`, ...at };
  if (reply.status !== "streaming") return { phase: "reading", label: "Reading the results", ...at };
  if (reply.content) return { phase: "answering", label: "Writing the answer", ...at };
  if (reply.thinking) return { phase: "thinking", label: "Thinking", ...at };
  if (modelReady === false && steps === 1) return { phase: "loading", label: `Loading ${reply.model ?? "the model"} into memory`, ...at };
  return { phase: "reading", label: reply.final ? "Preparing the answer" : steps > 1 ? "Reading the results" : "Reading the conversation", ...at };
}
