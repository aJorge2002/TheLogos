import { useCallback, useEffect, useState } from "react";
import { api } from "../api/client";
import type { Approval, ModelInfo, Plan, PlanStatus, PlanStep } from "../api/types";
import { relativeTime } from "../lib/format";
import { Dialog } from "./Dialog";
import { Markdown } from "./Markdown";

const errorText = (e: unknown) => (e instanceof Error ? e.message : String(e));

const STATUS: Record<PlanStatus, { label: string; className: string }> = {
  proposed: { label: "Waiting for your review", className: "border-bronze text-bronze-bright" },
  approved: { label: "Approved", className: "border-line text-parchment" },
  running: { label: "Running", className: "border-olive text-olive" },
  waiting: { label: "Needs your approval", className: "border-amber text-amber" },
  paused: { label: "Paused", className: "border-line text-muted" },
  done: { label: "Done", className: "border-olive text-olive" },
  failed: { label: "Failed", className: "border-terracotta text-terracotta" },
  cancelled: { label: "Cancelled", className: "border-line text-muted" },
  rejected: { label: "Rejected", className: "border-line text-muted" },
};

const STEP_MARK: Record<PlanStep["status"], string> = { pending: "○", running: "◐", done: "✓", failed: "✗", skipped: "–" };

/** How many plans need the user (a review or an approval): shown on the sidebar button. */
export const needsAttention = (plans: Plan[]) => plans.filter((p) => p.status === "proposed" || p.status === "waiting").length;

interface Props {
  onClose: () => void;
  onOpenConversation: (id: number) => void;
}

/** Plans: review and approve what the model proposed, follow runs, answer their approvals. */
export function PlansDialog({ onClose, onOpenConversation }: Props) {
  const [plans, setPlans] = useState<Plan[] | null>(null);
  const [approvals, setApprovals] = useState<Approval[]>([]);
  const [error, setError] = useState<string | null>(null);

  const refresh = useCallback(async () => {
    try {
      const [p, a] = await Promise.all([api.plans(), api.approvals()]);
      setPlans(p);
      setApprovals(a);
    } catch (e) {
      setError(errorText(e));
    }
  }, []);

  useEffect(() => {
    void refresh();
    const timer = window.setInterval(() => void refresh(), 2000);
    return () => window.clearInterval(timer);
  }, [refresh]);

  async function run(action: () => Promise<unknown>) {
    try {
      await action();
      setError(null);
    } catch (e) {
      setError(errorText(e));
    }
    await refresh();
  }

  return (
    <Dialog title="Plans" onClose={onClose} wide>
      <div className="max-h-[75vh] space-y-4 overflow-y-auto px-5 py-4">
        <p className="text-xs text-muted">
          Multi-step work The Logos proposed in a chat. Nothing runs until you approve it; each step uses the same tools and asks for the same
          approvals as a chat. Scheduled plans run while The Logos is open.
        </p>
        {error && (
          <p role="alert" className="text-sm text-terracotta">
            {error}
          </p>
        )}
        {plans === null && <p className="text-sm text-muted">Loading…</p>}
        {plans?.length === 0 && (
          <p className="text-sm text-parchment">
            No plans yet. Ask in a chat, for example: <em>“Every weekday at 8:00, check my notes for open tasks and write me a briefing.”</em>
          </p>
        )}
        {plans?.map((plan) => (
          <PlanCard
            key={plan.id}
            plan={plan}
            approvals={approvals.filter((a) => a.conversation_id !== null && a.conversation_id === plan.conversation_id)}
            onAction={run}
            onOpenConversation={(id) => {
              onOpenConversation(id);
              onClose();
            }}
          />
        ))}
      </div>
    </Dialog>
  );
}

function PlanCard({
  plan,
  approvals,
  onAction,
  onOpenConversation,
}: {
  plan: Plan;
  approvals: Approval[];
  onAction: (action: () => Promise<unknown>) => Promise<void>;
  onOpenConversation: (id: number) => void;
}) {
  const [editing, setEditing] = useState(false);
  const [confirmDelete, setConfirmDelete] = useState(false);
  const status = STATUS[plan.status];
  const act = (name: Parameters<typeof api.planAction>[1]) => () => void onAction(() => api.planAction(plan.id, name));

  if (editing) return <PlanEditor plan={plan} onDone={() => setEditing(false)} onAction={onAction} />;

  return (
    <article className="rounded-md border border-line bg-ash px-4 py-3" aria-label={`Plan: ${plan.title}`}>
      <header className="flex flex-wrap items-start justify-between gap-2">
        <div className="min-w-0">
          <h3 className="font-serif text-base text-ivory">{plan.title}</h3>
          <p className="text-sm text-parchment">{plan.goal}</p>
        </div>
        <span className={`shrink-0 rounded-full border px-2 py-0.5 text-xs ${status.className}`}>{status.label}</span>
      </header>
      <p className="mt-1 text-xs text-muted">
        {plan.schedule_text}
        {plan.status === "approved" && plan.next_run_at && ` · next run ${relativeTime(plan.next_run_at)}`}
        {` · ${plan.model ?? "the chat's model"}`}
        {plan.runs > 0 && ` · ran ${plan.runs} time${plan.runs === 1 ? "" : "s"}`}
        {plan.last_run_at && `, last ${relativeTime(plan.last_run_at)}`}
      </p>

      <ol className="mt-2 space-y-1">
        {plan.steps.map((step) => (
          <li key={step.id} className="text-sm">
            <span className={`mr-2 font-mono ${step.status === "done" ? "text-olive" : step.status === "failed" ? "text-terracotta" : step.status === "running" ? "text-bronze-bright" : "text-muted"}`}>
              {STEP_MARK[step.status]}
            </span>
            <span className="text-parchment">
              {step.ordinal}. {step.title}
            </span>
            {(step.result || step.error) && (
              <details className="mt-1 ml-6">
                <summary className="cursor-pointer text-xs text-muted select-none hover:text-parchment">{step.error ? "Why it failed" : "Result"}</summary>
                <div className="mt-1 max-h-60 overflow-y-auto rounded border border-line/70 bg-obsidian px-3 py-2 text-sm">
                  {step.error ? <p className="text-terracotta">{step.error}</p> : <Markdown text={step.result ?? ""} />}
                </div>
              </details>
            )}
          </li>
        ))}
      </ol>

      {approvals.map((approval) => (
        <div key={approval.id} className="mt-3 rounded-md border border-amber/60 bg-amber/5 px-3 py-2" role="group" aria-label="Approval request">
          <p className="text-sm text-ivory">
            The plan wants to use <span className="font-mono">{approval.tool}</span>
          </p>
          <pre className="mt-1 max-h-32 overflow-auto font-mono text-xs whitespace-pre-wrap text-parchment">{JSON.stringify(approval.arguments, null, 2)}</pre>
          <p className="mt-1 text-xs text-amber">{approval.reason}</p>
          <div className="mt-2 flex justify-end gap-2">
            <button type="button" className="btn-ghost py-1" onClick={() => void onAction(() => api.decideApproval(approval.id, false))}>
              Deny
            </button>
            <button type="button" className="btn-primary py-1" onClick={() => void onAction(() => api.decideApproval(approval.id, true))}>
              Allow once
            </button>
          </div>
        </div>
      ))}

      {plan.error && <p className="mt-2 text-xs text-terracotta">{plan.error}</p>}

      <footer className="mt-3 flex flex-wrap items-center justify-end gap-2">
        {plan.conversation_id && (
          <button type="button" className="mr-auto text-xs text-muted underline underline-offset-2 hover:text-ivory" onClick={() => onOpenConversation(plan.conversation_id!)}>
            Open its conversation
          </button>
        )}
        {plan.status === "proposed" && (
          <>
            <button type="button" className="btn-ghost py-1" onClick={act("reject")}>
              Reject
            </button>
            <button type="button" className="btn-ghost py-1" onClick={() => setEditing(true)}>
              Edit
            </button>
            <button type="button" className="btn-primary py-1" onClick={act("approve")}>
              {plan.schedule ? "Approve schedule" : "Approve and run"}
            </button>
          </>
        )}
        {plan.status === "approved" && (
          <button type="button" className="btn-ghost py-1" onClick={act("run")}>
            Run now
          </button>
        )}
        {(plan.status === "approved" || plan.status === "running" || plan.status === "waiting") && (
          <>
            <button type="button" className="btn-ghost py-1" onClick={act("pause")} title="Stop after the current step">
              Pause
            </button>
            <button type="button" className="btn-ghost py-1" onClick={act("cancel")}>
              Cancel
            </button>
          </>
        )}
        {plan.status === "paused" && (
          <>
            <button type="button" className="btn-ghost py-1" onClick={() => setEditing(true)}>
              Edit
            </button>
            <button type="button" className="btn-ghost py-1" onClick={act("cancel")}>
              Cancel
            </button>
            <button type="button" className="btn-primary py-1" onClick={act("resume")}>
              Resume
            </button>
          </>
        )}
        {(plan.status === "done" || plan.status === "failed" || plan.status === "cancelled") && (
          <>
            <button type="button" className="btn-ghost py-1" onClick={() => setEditing(true)}>
              Edit
            </button>
            <button type="button" className="btn-ghost py-1" onClick={act("run")}>
              Run again
            </button>
          </>
        )}
        {(plan.status === "done" || plan.status === "failed" || plan.status === "cancelled" || plan.status === "rejected") &&
          (confirmDelete ? (
            <>
              <span className="text-xs text-terracotta">Delete this plan permanently?</span>
              <button type="button" className="btn-ghost py-1" onClick={() => setConfirmDelete(false)}>
                Keep
              </button>
              <button type="button" className="btn-danger py-1" onClick={() => void onAction(() => api.deletePlan(plan.id))}>
                Delete permanently
              </button>
            </>
          ) : (
            <button type="button" className="btn-ghost py-1" onClick={() => setConfirmDelete(true)}>
              Delete
            </button>
          ))}
      </footer>
    </article>
  );
}

function PlanEditor({ plan, onDone, onAction }: { plan: Plan; onDone: () => void; onAction: (action: () => Promise<unknown>) => Promise<void> }) {
  const [title, setTitle] = useState(plan.title);
  const [goal, setGoal] = useState(plan.goal);
  const [schedule, setSchedule] = useState(scheduleText(plan));
  const [steps, setSteps] = useState(plan.steps.map((s) => ({ title: s.title, instruction: s.instruction })));
  const [model, setModel] = useState(plan.model ? `${plan.provider}/${plan.model}` : "");
  const [models, setModels] = useState<ModelInfo[]>([]);
  useEffect(() => {
    void api
      .models()
      .then((r) => setModels(r.models))
      .catch(() => undefined);
  }, []);
  const chosen = models.find((m) => m.id === model);

  const setStep = (index: number, changes: Partial<{ title: string; instruction: string }>) =>
    setSteps((current) => current.map((s, i) => (i === index ? { ...s, ...changes } : s)));

  return (
    <article className="space-y-3 rounded-md border border-bronze/60 bg-ash px-4 py-3" aria-label={`Editing plan: ${plan.title}`}>
      <div>
        <label className="label" htmlFor={`plan-title-${plan.id}`}>
          Title
        </label>
        <input id={`plan-title-${plan.id}`} className="field" value={title} maxLength={120} onChange={(e) => setTitle(e.target.value)} />
      </div>
      <div>
        <label className="label" htmlFor={`plan-goal-${plan.id}`}>
          Goal
        </label>
        <textarea id={`plan-goal-${plan.id}`} className="field min-h-16" value={goal} maxLength={2000} onChange={(e) => setGoal(e.target.value)} />
      </div>
      <div>
        <label className="label" htmlFor={`plan-schedule-${plan.id}`}>
          Schedule
        </label>
        <input
          id={`plan-schedule-${plan.id}`}
          className="field"
          placeholder="Once — or 'daily 08:00', 'weekdays 07:30', 'weekly monday 09:00', 'every 4 hours'"
          value={schedule}
          onChange={(e) => setSchedule(e.target.value)}
        />
      </div>
      <div>
        <label className="label" htmlFor={`plan-model-${plan.id}`}>
          Model
        </label>
        <select id={`plan-model-${plan.id}`} className="field" value={model} onChange={(e) => setModel(e.target.value)}>
          <option value="">The model of the chat it came from</option>
          {models.map((m) => (
            <option key={m.id} value={m.id}>
              {m.name}
            </option>
          ))}
        </select>
        <p className="mt-0.5 text-xs text-muted">Bigger models (e.g. gpt-oss:20b) follow multi-step work more closely; smaller ones are faster.</p>
      </div>
      <fieldset className="space-y-2">
        <legend className="label">Steps</legend>
        {steps.map((step, index) => (
          <div key={index} className="rounded border border-line/70 p-2">
            <div className="flex gap-2">
              <span className="pt-1.5 font-mono text-xs text-muted">{index + 1}.</span>
              <input className="field py-1" aria-label={`Step ${index + 1} title`} value={step.title} maxLength={120} onChange={(e) => setStep(index, { title: e.target.value })} />
              <button type="button" className="text-xs text-muted hover:text-terracotta" disabled={steps.length === 1} onClick={() => setSteps((c) => c.filter((_, i) => i !== index))}>
                Remove
              </button>
            </div>
            <textarea
              className="field mt-1 min-h-14 py-1 text-sm"
              aria-label={`Step ${index + 1} instruction`}
              value={step.instruction}
              maxLength={4000}
              onChange={(e) => setStep(index, { instruction: e.target.value })}
            />
          </div>
        ))}
        {steps.length < 12 && (
          <button type="button" className="btn-ghost py-1 text-xs" onClick={() => setSteps((c) => [...c, { title: "", instruction: "" }])}>
            Add a step
          </button>
        )}
      </fieldset>
      <div className="flex justify-end gap-2">
        <button type="button" className="btn-ghost py-1" onClick={onDone}>
          Discard changes
        </button>
        <button
          type="button"
          className="btn-primary py-1"
          disabled={!title.trim() || !goal.trim() || steps.some((s) => !s.title.trim() || !s.instruction.trim())}
          onClick={() =>
            void onAction(() =>
              api.editPlan(plan.id, { title, goal, steps, schedule, provider: chosen?.provider ?? null, model: chosen?.name ?? null }),
            ).then(onDone)
          }
        >
          Save plan
        </button>
      </div>
    </article>
  );
}

function scheduleText(plan: Plan): string {
  const s = plan.schedule as { every?: string; at?: string; day?: number; n?: number } | null;
  if (!s) return "";
  if (s.every === "hours") return `every ${s.n} hours`;
  if (s.every === "day") return `daily ${s.at}`;
  if (s.every === "weekday") return `weekdays ${s.at}`;
  const days = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"];
  return `weekly ${days[s.day ?? 0]} ${s.at}`;
}
