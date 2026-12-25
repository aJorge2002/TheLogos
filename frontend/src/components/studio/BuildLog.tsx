import type { ReactNode } from "react";
import { api } from "../../api/client";
import type { BuildPhase, BuildResult, Runtime, WorkOrder } from "../../api/types";
import { formatDuration } from "../../lib/format";
import { CheckIcon } from "../icons";
import { Dot, useElapsed } from "../ui";
import { PHASES, liveStage, phaseStates, refusalReasons, seconds, type PhaseState } from "./projects";

function Marker({ state }: { state: PhaseState }) {
  return (
    <span className="grid h-5 w-5 shrink-0 place-items-center">
      {state === "done" ? <CheckIcon size={14} className="text-olive" /> : <Dot tone={state === "running" ? "working" : state === "stopped" ? "error" : "idle"} />}
    </span>
  );
}

function Ticking({ from }: { from?: string }) {
  const elapsed = useElapsed(from);
  return elapsed === null ? null : <>{formatDuration(elapsed)}</>;
}

/** What one phase produced. Everything here is read from the order itself. */
function Produced({ phase, order, siteId, filesIn }: { phase: BuildPhase; order: WorkOrder; siteId: number | null; filesIn: string | null }): ReactNode {
  const r = order.result as BuildResult;
  if (phase === "understand" && r.understand)
    return (
      <>
        <p className="text-parchment first-letter:uppercase">{r.understand.category}</p>
        {r.understand.notes.map((n) => (
          <p key={n}>{n}</p>
        ))}
      </>
    );
  if (phase === "brief" && r.brief)
    return (
      <>
        <p className="flex flex-wrap items-center gap-x-2 text-parchment">
          {r.brief.theme_label ?? r.brief.theme}
          <span className="inline-block h-3 w-3 rounded-sm border border-line-strong" style={{ background: r.brief.accent }} />
          <span className="font-mono text-xs">{r.brief.accent}</span>
          <span className="text-muted">{r.brief.accent_from === "trade" ? "chosen for the trade" : `from ${r.brief.accent_from}`}</span>
        </p>
        {r.brief.sources.length > 0 && <p>Applied notes from {r.brief.sources.join(", ")}</p>}
      </>
    );
  if (phase === "copy") {
    const refused = r.copy_checks ?? [];
    return (
      <>
        {r.copy && (
          <p className="text-parchment">
            “{r.copy.hero_headline}”{r.model && <span className="text-muted"> by {r.model}</span>}
          </p>
        )}
        {refused.length > 0 && (
          <details open={!r.copy}>
            <summary className="hover:text-parchment">
              {refused.length === 1 ? "1 draft was refused by the checks and rewritten" : `${refused.length} drafts were refused by the checks`}
            </summary>
            <ol className="mt-1 space-y-1.5 border-l border-line-strong pl-3">
              {refused.map((why, i) => (
                <li key={i}>
                  <span className="text-parchment">Draft {i + 1}</span>
                  <ul className="list-disc pl-4">
                    {refusalReasons(why).map((reason) => (
                      <li key={reason}>{reason}</li>
                    ))}
                  </ul>
                </li>
              ))}
            </ol>
          </details>
        )}
      </>
    );
  }
  if (phase === "photos" && r.photos && filesIn === null) return <p>These photos are in an earlier version, under Files.</p>;
  if (phase === "photos" && r.photos && siteId !== null) {
    return (
      <>
        <div className="flex flex-wrap gap-2 pt-0.5">
          {Object.entries(r.photos).map(([slot, path]) => (
            <img
              key={slot}
              src={`${api.siteUrl(siteId, filesIn + path)}?o=${order.id}`}
              alt={r.copy?.image_prompts?.[slot === "hero" ? 0 : Number(slot.slice(-1))] ?? "Generated photo"}
              title={r.copy?.image_prompts?.[slot === "hero" ? 0 : Number(slot.slice(-1))]}
              className="h-16 w-24 rounded border border-line object-cover"
            />
          ))}
        </div>
        {!!r.photos_kept && <p>{r.photos_kept === 4 ? "Kept the photos: the change does not concern them" : `Kept ${r.photos_kept} of 4`}</p>}
      </>
    );
  }
  if (phase === "page" && r.checks)
    return (
      <ul className="grid gap-x-6 gap-y-1 pt-0.5 sm:grid-cols-2">
        {r.checks.map((c) => (
          <li key={c.label} className="flex items-baseline gap-2">
            <Dot tone={c.status === "pass" ? "ok" : c.status === "warn" ? "attention" : "error"} />
            <span className="min-w-0">
              <span className="text-parchment">{c.label}</span> {c.detail}
              {c.status === "fail" && <span className="sr-only"> (failed)</span>}
            </span>
          </li>
        ))}
      </ul>
    );
  return null;
}

/** Where this order's files are now: being made, live, or set aside by a later version. Null: not known. */
export function folderOf(order: WorkOrder, orders: WorkOrder[]): string | null {
  if (order.status !== "done") return ".staging/";
  const next = orders.filter((o) => o.id > order.id && o.status === "done").sort((a, b) => a.id - b.id)[0];
  if (!next) return "";
  const version = (next.result as BuildResult).swap?.version;
  return version ? `versions/${version}/` : null;
}

/** A build, phase by phase: what is happening now, what each phase made, and how long it really took. */
export function BuildLog({ order, orders, siteId, runtime, onOpenTranscript }: { order: WorkOrder; /** All of this website's orders. */ orders: WorkOrder[]; siteId: number | null; runtime: Runtime | null; onOpenTranscript: (id: number) => void }) {
  const states = phaseStates(order);
  const result = order.result as BuildResult;
  const stage = liveStage(order, runtime);
  return (
    <div>
      <ol aria-label="Build phases" className="panel divide-y divide-line">
        {PHASES.map(({ key, label }) => {
          const state = states[key];
          const timing = result.timings?.[key];
          const took = seconds(timing?.started_at, timing?.finished_at);
          return (
            <li key={key} aria-current={state === "running" ? "step" : undefined} className="flex gap-2.5 px-3.5 py-2.5 text-[13px]">
              <Marker state={state} />
              <div className="min-w-0 flex-1 space-y-1 text-muted">
                <p className={state === "pending" ? "text-muted" : "font-medium text-ivory"}>{label}</p>
                {state === "running" && (
                  <p className="text-bronze-bright" aria-live="polite">
                    {order.progress || "Starting"}
                    {stage && <span className="text-muted">. {stage}.</span>}
                  </p>
                )}
                {state === "skipped" && <p>No image model is installed.</p>}
                <Produced phase={key} order={order} siteId={siteId} filesIn={folderOf(order, orders)} />
              </div>
              <span className="shrink-0 text-xs text-muted tabular-nums">{state === "running" ? <Ticking from={timing?.started_at} /> : took !== null && (took < 1 ? "under 1s" : formatDuration(took))}</span>
            </li>
          );
        })}
      </ol>
      {order.conversation_id !== null && (
        <p className="mt-2 text-xs text-muted">
          <button type="button" className="link" onClick={() => onOpenTranscript(order.conversation_id!)}>
            Read the full exchange with the model
          </button>
        </p>
      )}
    </div>
  );
}
