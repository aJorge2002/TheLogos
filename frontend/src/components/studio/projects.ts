import type { BuildPhase, BuildResult, PageCheck, Runtime, Site, WorkOrder } from "../../api/types";
import type { Tone } from "../ui";

/** One business's website: the finished site (if any) and every order Web Studio worked on for it. */
export interface Project {
  id: number; // the business
  name: string;
  site: Site | null;
  /** Newest first. */
  orders: WorkOrder[];
}

const OPEN = new Set(["queued", "running", "waiting_owner"]);

export function toProjects(sites: Site[], orders: WorkOrder[]): Project[] {
  const found = new Map<number, Project>();
  for (const order of [...orders].sort((a, b) => b.id - a.id)) {
    if (order.prospect_id === null) continue;
    const project = found.get(order.prospect_id) ?? { id: order.prospect_id, name: order.prospect_name ?? "Unnamed", site: null, orders: [] };
    project.orders.push(order);
    found.set(project.id, project);
  }
  for (const site of sites) {
    const project = found.get(site.prospect_id) ?? { id: site.prospect_id, name: site.prospect_name, site: null, orders: [] };
    project.site = site;
    found.set(project.id, project);
  }
  // Work in progress first, then the most recently touched.
  const touched = (p: Project) => [p.site?.updated_at ?? "", p.orders[0]?.finished_at ?? "", p.orders[0]?.created_at ?? ""].sort().at(-1)!;
  return [...found.values()].sort((a, b) => Number(!!openOrder(b)) - Number(!!openOrder(a)) || touched(b).localeCompare(touched(a)));
}

export const openOrder = (p: Project): WorkOrder | null => p.orders.find((o) => OPEN.has(o.status)) ?? null;
/** A finished version is online in the site's folder. */
export const isLive = (p: Project): boolean => p.site?.status === "ready";
/** The last attempt failed or was cancelled, and nothing newer replaced it. */
export function brokenOrder(p: Project): WorkOrder | null {
  const last = p.orders[0];
  return last && (last.status === "failed" || (last.status === "cancelled" && !isLive(p))) ? last : null;
}

export function projectStatus(p: Project): { tone: Tone; label: string } {
  const open = openOrder(p);
  if (open?.status === "running") return { tone: "working", label: open.progress || "Starting" };
  if (open?.status === "waiting_owner") return { tone: "attention", label: "Waiting for you" };
  if (open) return { tone: "idle", label: "Waiting its turn" };
  const broken = brokenOrder(p);
  if (broken?.status === "failed") return { tone: "error", label: isLive(p) ? "Last change failed" : "Build failed" };
  if (broken) return { tone: "idle", label: "Cancelled" };
  return isLive(p) ? { tone: "ok", label: "Ready" } : { tone: "idle", label: "Not built" };
}

export const seconds = (from?: string | null, to?: string | null): number | null =>
  from && to ? Math.max(0, (new Date(to).getTime() - new Date(from).getTime()) / 1000) : null;

/** How long a full build takes on this computer: the median of recent ones that ran without a restart. */
export function typicalBuildSeconds(orders: WorkOrder[]): number | null {
  const took = orders
    .filter((o) => o.kind === "build_site" && o.status === "done" && o.attempts === 1)
    .slice(0, 9)
    .map((o) => seconds(o.started_at, o.finished_at))
    .filter((s): s is number => s !== null && s > 0)
    .sort((a, b) => a - b);
  return took.length ? took[Math.floor(took.length / 2)] : null;
}

export const PHASES: { key: BuildPhase; label: string }[] = [
  { key: "understand", label: "Understand the business" },
  { key: "brief", label: "Choose the design" },
  { key: "copy", label: "Write and check the copy" },
  { key: "photos", label: "Make the photos" },
  { key: "page", label: "Build and check the page" },
  { key: "previews", label: "Take previews" },
  { key: "publish", label: "Put it in place" },
];

export type PhaseState = "done" | "running" | "stopped" | "pending" | "skipped";

/** Which phases are finished, from what the order has stored (orders made before timings existed too). */
export function phaseStates(order: WorkOrder): Record<BuildPhase, PhaseState> {
  const result = order.result as BuildResult & { previews?: unknown };
  const finished = (key: BuildPhase): boolean => {
    if (result.timings?.[key]?.finished_at) return true;
    const stored = { understand: result.understand, brief: result.brief, copy: result.copy, photos: result.built, page: result.built, previews: result.previews, publish: order.status === "done" };
    return !!stored[key];
  };
  const states = {} as Record<BuildPhase, PhaseState>;
  let reached = false;
  for (const { key } of PHASES) {
    if (finished(key)) states[key] = key === "photos" && !Object.keys(result.photos ?? {}).length ? "skipped" : "done";
    else if (!reached) {
      reached = true;
      states[key] = order.status === "running" || order.status === "waiting_owner" ? "running" : order.status === "queued" ? "pending" : "stopped";
    } else states[key] = "pending";
  }
  return states;
}

export function checksSummary(checks: PageCheck[]): { tone: Tone; text: string } {
  const failed = checks.filter((c) => c.status === "fail");
  const warned = checks.filter((c) => c.status === "warn");
  if (failed.length) return { tone: "error", text: `${failed.length} of ${checks.length} page checks failed` };
  if (warned.length) return { tone: "attention", text: `Page checks passed, details ${warned[0].detail}` };
  return { tone: "ok", text: `All ${checks.length} page checks passed` };
}

/** What the model is doing at this moment, when it is this order's department at work. */
export function liveStage(order: WorkOrder, runtime: Runtime | null): string | null {
  const stage = runtime?.working.find((w) => w.id === order.id)?.stage;
  return stage ? { reading: "The model is reading the brief", thinking: "The model is reasoning", writing: "The model is writing" }[stage] : null;
}

/** Why a draft was refused, for a person: what was wrong, without the instructions meant for the model. */
export function refusalReasons(problem: string): string[] {
  return problem
    .replace(/^\d+ problems, fix all of them in one answer:\s*/, "")
    .split(/\s*\(\d+\)\s+/)
    .map((p) => p.split(/\. (?=Rewrite|Those are)|: (?=rewrite|give each|it must|write \d)|, so (?=leave)/)[0].trim().replace(/ — /g, ": ").replace(/\.+$/, ""))
    .filter(Boolean)
    .map((p) => p[0].toUpperCase() + p.slice(1));
}
