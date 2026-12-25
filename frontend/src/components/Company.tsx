import { useCallback, useEffect, useMemo, useState, type FormEvent } from "react";
import { api } from "../api/client";
import type { AgencySettings, Approval, CompanyToday, Department, ModelInfo, OrderStatus, OutreachDraft, Site, WorkOrder } from "../api/types";
import { usePolling } from "../hooks/usePolling";
import { copyText, errorText, relativeTime } from "../lib/format";
import { Loading, Notice, Status, type Tone } from "./ui";

export const DEPARTMENTS: { key: Department; label: string; job: string }[] = [
  { key: "director", label: "Director", job: "Oversees the floor, opens work for the others" },
  { key: "sales", label: "Sales", job: "Qualifies businesses and follows up" },
  { key: "web_studio", label: "Web Studio", job: "Business name in, finished website out" },
  { key: "outreach", label: "Outreach", job: "Email drafts you approve and send yourself" },
];

export const ORDER_STATUS: Record<OrderStatus, { label: string; tone: Tone }> = {
  queued: { label: "Queued", tone: "idle" },
  running: { label: "Working", tone: "working" },
  waiting_owner: { label: "Waiting for you", tone: "attention" },
  done: { label: "Done", tone: "ok" },
  failed: { label: "Failed", tone: "error" },
  cancelled: { label: "Cancelled", tone: "idle" },
};

// --- Floor -------------------------------------------------------------------------------------------

/** The company at a glance: one column per department, work orders with live progress and handoffs. */
export function Floor({ onOpenOutreach, onOpenSite }: { onOpenOutreach: () => void; onOpenSite: (prospectId: number) => void }) {
  const load = useCallback(() => Promise.all([api.companyFloor(), api.approvals()]), []);
  const { data, error, refresh } = usePolling(load, 2500);
  const [message, setMessage] = useState<string | null>(null);
  const [highlight, setHighlight] = useState<number | null>(null);

  async function act(run: () => Promise<unknown>) {
    try {
      await run();
      setMessage(null);
      await refresh();
    } catch (e) {
      setMessage(errorText(e));
    }
  }

  if (!data) return error ? <Notice tone="error">{error}</Notice> : <Loading />;
  const [floor, approvals] = data;
  const byId = new Map(floor.orders.map((o) => [o.id, o]));

  return (
    <div className="space-y-4">
      {!floor.running && <Notice tone="attention">The departments are not running. Restart The Logos to continue their work.</Notice>}
      {(floor.waiting_owner.length > 0 || floor.drafts_waiting > 0) && (
        <section aria-label="Waiting for you" className="rounded-lg border border-amber/40 bg-amber/5 px-3 py-2.5">
          <h3 className="mb-1 section-title text-amber">Waiting for you</h3>
          <ul className="space-y-1 text-sm">
            {floor.waiting_owner.map((o) => (
              <li key={o.id} className="flex flex-wrap items-center gap-2">
                <span className="text-ivory">{o.prospect_name}</span>
                <span className="text-xs text-muted">{o.progress}</span>
                {o.department === "outreach" ? (
                  <button type="button" className="btn-ghost ml-auto btn-small" onClick={onOpenOutreach}>
                    Review draft
                  </button>
                ) : (
                  <button type="button" className="btn-ghost ml-auto btn-small" onClick={() => void act(() => api.orderAction(o.id, "resolve"))}>
                    Done
                  </button>
                )}
              </li>
            ))}
          </ul>
        </section>
      )}
      {message && <p className="text-sm text-terracotta">{message}</p>}
      <div className="grid gap-3 md:grid-cols-2 xl:grid-cols-4">
        {DEPARTMENTS.map((d) => {
          const status = floor.departments.find((x) => x.key === d.key);
          const orders = floor.orders.filter((o) => o.department === d.key);
          const order = (s: OrderStatus[]) => orders.filter((o) => s.includes(o.status));
          return (
            <section key={d.key} aria-label={d.label} className="panel flex min-w-0 flex-col">
              <header className="border-b border-line px-3 py-2">
                <div className="flex items-baseline justify-between gap-2">
                  <h3 className="text-sm font-semibold text-ivory">{d.label}</h3>
                  {status && status.auto_handoff === false && <span className="text-[11px] text-muted">hand-off off</span>}
                </div>
                <p className="text-xs text-muted">{d.job}</p>
                {status && <p className="mt-1.5 min-h-4 text-xs text-parchment">{countsText(status.counts)}</p>}
              </header>
              <div className="space-y-2 p-2">
                {orders.length === 0 && <p className="px-1.5 py-1 text-xs text-muted">No work here.</p>}
                {[...order(["running"]), ...order(["waiting_owner"]), ...order(["queued"]).reverse(), ...order(["failed"]), ...order(["done", "cancelled"])].map((o) => (
                  <OrderCard
                    key={o.id}
                    order={o}
                    parent={o.parent_id ? byId.get(o.parent_id) : undefined}
                    handedTo={floor.orders.filter((c) => c.parent_id === o.id)}
                    stuck={floor.stuck.includes(o.id)}
                    highlighted={highlight === o.id}
                    approvals={approvals.filter((a) => a.conversation_id !== null && a.conversation_id === o.conversation_id)}
                    onFocus={setHighlight}
                    onAct={act}
                    onOpenOutreach={onOpenOutreach}
                    onOpenSite={onOpenSite}
                  />
                ))}
              </div>
            </section>
          );
        })}
      </div>
    </div>
  );
}

/** Only what is not zero: four zeros on every column hid the one number that mattered. */
export function countsText(counts: Record<OrderStatus, number>): string {
  const parts = [
    [counts.running, "working"],
    [counts.waiting_owner, "waiting for you"],
    [counts.queued, "queued"],
    [counts.failed, "failed today"],
    [counts.done, "done today"],
  ] as const;
  return parts.filter(([n]) => n > 0).map(([n, label]) => `${n} ${label}`).join(", ") || "Idle";
}

function OrderCard({
  order,
  parent,
  handedTo,
  stuck,
  highlighted,
  approvals,
  onFocus,
  onAct,
  onOpenOutreach,
  onOpenSite,
}: {
  order: WorkOrder;
  parent?: WorkOrder;
  handedTo: WorkOrder[];
  stuck: boolean;
  highlighted: boolean;
  approvals: Approval[];
  onFocus: (id: number | null) => void;
  onAct: (run: () => Promise<unknown>) => Promise<void>;
  onOpenOutreach: () => void;
  onOpenSite: (prospectId: number) => void;
}) {
  const open = order.status === "queued" || order.status === "running" || order.status === "waiting_owner";
  return (
    <article
      id={`order-${order.id}`}
      aria-label={`${order.department_label}, ${order.prospect_name ?? order.kind_label}`}
      className={`rounded-md border px-2.5 py-2 text-[13px] transition-colors ${highlighted ? "border-parchment bg-charcoal" : "border-line bg-obsidian/40"}`}
    >
      <div className="flex items-start justify-between gap-2">
        <div className="min-w-0">
          <p className="truncate text-ivory">{order.prospect_name ?? "The company"}</p>
          <p className="text-xs text-muted">{order.kind_label}</p>
        </div>
        <Status tone={ORDER_STATUS[order.status].tone}>{ORDER_STATUS[order.status].label}</Status>
      </div>
      {order.progress && open && (
        <p className="mt-1 text-xs text-parchment" aria-live="polite">
          {order.progress}
        </p>
      )}
      {order.status === "done" && order.progress && <p className="mt-1 text-xs text-muted">{order.progress}</p>}
      {stuck && <p className="mt-1 text-xs text-amber">Working for a long time. It may be stuck.</p>}
      {order.error && order.status === "failed" && <p className="mt-1 line-clamp-4 text-xs break-words text-terracotta" title={order.error}>{order.error}</p>}
      {order.not_before && order.status === "queued" && <p className="mt-1 text-xs text-muted">Due {order.not_before}</p>}
      {(parent || handedTo.length > 0) && (
        <p className="mt-1 flex flex-wrap gap-x-2 text-[11px] text-muted">
          {parent && (
            <button type="button" className="hover:text-ivory" onMouseEnter={() => onFocus(parent.id)} onMouseLeave={() => onFocus(null)} onClick={() => document.getElementById(`order-${parent.id}`)?.scrollIntoView({ behavior: "smooth", block: "center" })}>
              From {parent.department_label}
              {order.input.sent_back ? " (sent back)" : ""}
            </button>
          )}
          {handedTo.map((c) => (
            <button key={c.id} type="button" className="hover:text-ivory" onMouseEnter={() => onFocus(c.id)} onMouseLeave={() => onFocus(null)} onClick={() => document.getElementById(`order-${c.id}`)?.scrollIntoView({ behavior: "smooth", block: "center" })}>
              Handed to {c.department_label}
            </button>
          ))}
        </p>
      )}
      {approvals.map((approval) => (
        <div key={approval.id} className="mt-2 rounded border border-amber/60 bg-amber/5 px-2 py-1.5" role="group" aria-label="Approval request">
          <p className="text-xs text-amber">
            Wants to use <span className="font-mono">{approval.tool}</span>. {approval.reason}
          </p>
          <div className="mt-1 flex justify-end gap-2">
            <button type="button" className="btn-ghost btn-small" onClick={() => void onAct(() => api.decideApproval(approval.id, false))}>
              Deny
            </button>
            <button type="button" className="btn-primary btn-small" onClick={() => void onAct(() => api.decideApproval(approval.id, true))}>
              Approve
            </button>
          </div>
        </div>
      ))}
      <div className="mt-1.5 flex flex-wrap justify-end gap-1.5 empty:hidden">
        {(order.status === "failed" || order.status === "cancelled") && (
          <button type="button" className="btn-primary btn-small" onClick={() => void onAct(() => api.orderAction(order.id, "retry"))}>
            Retry
          </button>
        )}
        {order.status === "waiting_owner" && order.department === "outreach" && (
          <button type="button" className="btn-primary btn-small" onClick={onOpenOutreach}>
            Review draft
          </button>
        )}
        {order.status === "waiting_owner" && order.department !== "outreach" && (
          <button type="button" className="btn-primary btn-small" onClick={() => void onAct(() => api.orderAction(order.id, "resolve"))}>
            Done
          </button>
        )}
        {order.department === "web_studio" && order.prospect_id !== null && order.status !== "queued" && (
          <button type="button" className="btn-ghost btn-small" onClick={() => onOpenSite(order.prospect_id!)}>
            {order.status === "done" ? "See website" : "See build"}
          </button>
        )}
        {open && (
          <button type="button" className="btn-ghost btn-small" onClick={() => void onAct(() => api.orderAction(order.id, "cancel"))}>
            Cancel
          </button>
        )}
      </div>
    </article>
  );
}

/** For the Today tab: each department's day in one line, and what waits for the owner. */
export function DepartmentsToday({ company, onOpenFloor }: { company: CompanyToday; onOpenFloor: () => void }) {
  return (
    <section aria-label="Departments">
      <div className="mb-2 flex items-baseline justify-between">
        <h3 className="section-title">Departments</h3>
        <button type="button" className="text-xs text-muted underline underline-offset-2 hover:text-ivory" onClick={onOpenFloor}>
          Open the Floor
        </button>
      </div>
      <ul className="grid gap-2 sm:grid-cols-2">
        {company.departments.map((d) => (
          <li key={d.key} className="rounded-md border border-line px-3 py-2">
            <p className="text-sm text-ivory">{d.label}</p>
            <p className="text-xs text-muted">
              {d.working_on ? `${d.working_on.prospect_name ?? d.working_on.kind_label}: ${d.working_on.progress || "starting"}` : countsText(d.counts)}
            </p>
          </li>
        ))}
      </ul>
      {(company.waiting_owner.length > 0 || company.drafts_waiting > 0) && (
        <p className="mt-2 text-sm text-amber">
          {company.drafts_waiting > 0 && `${company.drafts_waiting} outreach draft${company.drafts_waiting === 1 ? "" : "s"} to review. `}
          {company.waiting_owner.filter((o) => o.department !== "outreach").map((o) => `${o.prospect_name}: ${o.progress}`).join(". ")}
        </p>
      )}
    </section>
  );
}

// --- Outreach ----------------------------------------------------------------------------------------

export function Outreach() {
  const load = useCallback(() => Promise.all([api.drafts(), api.sites()]), []);
  const { data, error, refresh } = usePolling(load, 5000);
  const [message, setMessage] = useState<{ text: string; error: boolean } | null>(null);

  async function act(run: () => Promise<unknown>, done?: string) {
    try {
      await run();
      if (done) setMessage({ text: done, error: false });
      await refresh();
    } catch (e) {
      setMessage({ text: errorText(e), error: true });
    }
  }

  if (!data) return error ? <Notice tone="error">{error}</Notice> : <Loading />;
  const [drafts, sites] = data;
  const open = drafts.filter((d) => d.status === "draft" || d.status === "approved");
  const sent = drafts.filter((d) => d.status === "sent");
  const siteFor = (d: OutreachDraft) => sites.find((s) => s.id === d.site_id);

  return (
    <div className="space-y-5">
      <p className="text-[13px] text-muted">
        The Logos never sends anything. Approve a draft, send it from your own email with the preview attached, then mark it sent.
      </p>
      {message && (
        <Notice tone={message.error ? "error" : "ok"} onDismiss={() => setMessage(null)}>
          {message.text}
        </Notice>
      )}
      <section aria-label="Drafts to review" className="space-y-3">
        <h3 className="section-title">To review</h3>
        {open.length === 0 && <p className="text-[13px] text-muted">No drafts waiting. Outreach writes one after Web Studio finishes a website.</p>}
        {open.map((d) => (
          <DraftCard key={`${d.id}-${d.updated_at}`} draft={d} site={siteFor(d)} onAct={act} />
        ))}
      </section>
      <section aria-label="Sent">
        <h3 className="mb-2 section-title">Sent</h3>
        {sent.length === 0 ? (
          <p className="text-sm text-muted">Nothing marked sent yet.</p>
        ) : (
          <ul className="space-y-1">
            {sent.map((d) => (
              <li key={d.id} className="flex flex-wrap items-baseline gap-2 text-sm">
                <span className="text-ivory">{d.prospect_name}</span>
                <span className="text-xs text-muted">
                  {d.kind === "follow_up" ? "Follow-up" : "First email"} “{d.subject}” {d.sent_at ? relativeTime(d.sent_at) : ""}
                </span>
              </li>
            ))}
          </ul>
        )}
      </section>
    </div>
  );
}

async function copy(text: string) {
  // Clipboard blocked (e.g. plain http on the phone): select the text by hand instead.
  if (!(await copyText(text))) window.prompt("Copy this:", text);
}

function DraftCard({ draft, site, onAct }: { draft: OutreachDraft; site?: Site; onAct: (run: () => Promise<unknown>, done?: string) => Promise<void> }) {
  const [subject, setSubject] = useState(draft.subject);
  const [body, setBody] = useState(draft.body);
  const [confirmDiscard, setConfirmDiscard] = useState(false);
  const changed = subject !== draft.subject || body !== draft.body;
  const words = useMemo(() => body.split("\n--\n")[0].split(/\s+/).filter(Boolean).length, [body]);
  const placeholders = /\[Add [^\]]+\]/.test(subject + body);
  const preview = site?.content.previews?.desktop;

  return (
    <article className="panel p-4" aria-label={`Draft for ${draft.prospect_name}`}>
      <div className="mb-2 flex flex-wrap items-baseline justify-between gap-2">
        <h4 className="text-ivory">
          {draft.prospect_name} <span className="ml-1 text-xs text-muted">{draft.kind === "follow_up" ? "Follow-up" : "First email"}</span>
        </h4>
        <Status tone={draft.status === "approved" ? "ok" : "attention"}>{draft.status === "approved" ? "Approved, ready to send" : "Draft to review"}</Status>
      </div>
      <p className="mb-2 text-xs text-muted">To: {draft.prospect_email || <span className="text-amber">no email address yet, add it in Prospects</span>}</p>
      <label className="label" htmlFor={`subject-${draft.id}`}>
        Subject
      </label>
      <input id={`subject-${draft.id}`} className="field mb-2" value={subject} onChange={(e) => setSubject(e.target.value)} />
      <label className="label" htmlFor={`body-${draft.id}`}>
        Email
      </label>
      <textarea id={`body-${draft.id}`} className="field min-h-56 leading-relaxed" value={body} onChange={(e) => setBody(e.target.value)} />
      <p className={`mt-1 text-xs ${words > 150 ? "text-amber" : "text-muted"}`}>
        {words} words before the footer{placeholders && <span className="text-amber">. Fill in the [Add …] placeholders before approving.</span>}
      </p>
      {site && (
        <p className="mt-1 text-xs text-muted">
          Attach: <span className="font-mono">{preview ? `${site.folder}\\${preview}` : "(no preview image)"}</span>{" "}
          <a className="link ml-1" href={api.siteUrl(site.id)} target="_blank" rel="noreferrer">
            open site
          </a>
        </p>
      )}
      <div className="mt-2 flex flex-wrap justify-end gap-1.5">
        {confirmDiscard ? (
          <>
            <span className="mr-auto text-xs text-terracotta">Discard this draft? The business stays in Prospects.</span>
            <button type="button" className="btn-ghost btn-small" onClick={() => setConfirmDiscard(false)}>
              Keep
            </button>
            <button type="button" className="btn-danger btn-small" onClick={() => void onAct(() => api.draftAction(draft.id, "discard"), "Draft discarded.")}>
              Discard
            </button>
          </>
        ) : (
          <button type="button" className="btn-ghost mr-auto btn-small" onClick={() => setConfirmDiscard(true)}>
            Discard
          </button>
        )}
        {site && (
          <button type="button" className="btn-ghost btn-small" onClick={() => void onAct(() => api.openSiteFolder(site.id))}>
            Open folder
          </button>
        )}
        <button type="button" className="btn-ghost btn-small" onClick={() => void copy(subject)}>
          Copy subject
        </button>
        <button type="button" className="btn-ghost btn-small" onClick={() => void copy(body)}>
          Copy email
        </button>
        {changed && (
          <button type="button" className="btn-ghost btn-small" onClick={() => void onAct(() => api.editDraft(draft.id, { subject, body }), "Saved.")}>
            Save changes
          </button>
        )}
        {draft.status === "draft" && !changed && (
          <button type="button" className="btn-primary btn-small" onClick={() => void onAct(() => api.draftAction(draft.id, "approve"), "Approved. Copy it into your email, send it, then mark it sent.")}>
            Approve
          </button>
        )}
        {draft.status === "approved" && !changed && (
          <button type="button" className="btn-primary btn-small" onClick={() => void onAct(() => api.draftAction(draft.id, "sent"), `Marked sent. ${draft.prospect_name} is now Contacted; the follow-up is scheduled.`)}>
            Mark sent
          </button>
        )}
      </div>
    </article>
  );
}

// --- Settings ----------------------------------------------------------------------------------------

export function CompanySettings() {
  const [values, setValues] = useState<AgencySettings | null>(null);
  const [models, setModels] = useState<ModelInfo[]>([]);
  const [message, setMessage] = useState<{ text: string; error: boolean } | null>(null);

  useEffect(() => {
    void api
      .companySettings()
      .then(setValues)
      .catch((e) => setMessage({ text: errorText(e), error: true }));
    void api
      .models()
      .then((r) => setModels(r.models.filter((m) => m.local)))
      .catch(() => undefined);
  }, []);

  if (!values) return message ? <Notice tone="error">{message.text}</Notice> : <Loading />;

  async function save(event: FormEvent) {
    event.preventDefault();
    if (!values) return;
    try {
      setValues(await api.saveCompanySettings(values));
      setMessage({ text: "Saved.", error: false });
    } catch (e) {
      setMessage({ text: errorText(e), error: true });
    }
  }

  const text = (key: "owner_name" | "agency_name" | "reply_email" | "postal_address", label: string, hint?: string) => (
    <div>
      <label className="label" htmlFor={`agency-${key}`}>
        {label}
      </label>
      <input id={`agency-${key}`} className="field" value={values[key]} onChange={(e) => setValues({ ...values, [key]: e.target.value })} />
      {hint && <p className="mt-0.5 text-xs text-muted">{hint}</p>}
    </div>
  );

  return (
    <form onSubmit={save} className="space-y-5" aria-label="Business settings">
      <section className="grid gap-3 sm:grid-cols-2">
        <h3 className="section-title sm:col-span-2">Your agency (used by Outreach)</h3>
        {text("owner_name", "Your name")}
        {text("agency_name", "Agency name", "Also the “Site by …” credit on each site.")}
        {text("reply_email", "Reply email")}
        {text("postal_address", "Postal address", "Required in commercial email; it goes in every draft's footer.")}
        <div className="sm:col-span-2">
          <label className="label" htmlFor="agency-offer">
            Offer
          </label>
          <textarea id="agency-offer" className="field min-h-16" value={values.offer} onChange={(e) => setValues({ ...values, offer: e.target.value })} />
        </div>
        <div>
          <label className="label" htmlFor="agency-delay">
            Follow up after (days)
          </label>
          <input
            id="agency-delay"
            type="number"
            min={1}
            max={90}
            className="field"
            value={values.follow_up_days}
            onChange={(e) => setValues({ ...values, follow_up_days: Number(e.target.value) || 7 })}
          />
        </div>
      </section>

      <section>
        <h3 className="mb-2 section-title">Departments</h3>
        <div className="space-y-2">
          {DEPARTMENTS.map((d) => (
            <div key={d.key} className="flex flex-wrap items-center gap-3 rounded border border-line px-3 py-2">
              <span className="w-24 text-sm text-ivory">{d.label}</span>
              <label className="flex items-center gap-1.5 text-xs text-parchment">
                <input
                  type="checkbox"
                  checked={values.auto_handoff[d.key]}
                  onChange={(e) => setValues({ ...values, auto_handoff: { ...values.auto_handoff, [d.key]: e.target.checked } })}
                />
                Hands off automatically
              </label>
              <label className="ml-auto flex items-center gap-1.5 text-xs text-muted">
                Model
                <select
                  className="field w-auto py-0.5 text-xs"
                  aria-label={`Model for ${d.label}`}
                  value={values.models[d.key] ?? ""}
                  onChange={(e) => setValues({ ...values, models: { ...values.models, [d.key]: e.target.value || null } })}
                >
                  <option value="">Default (qwen3:8b)</option>
                  {models.map((m) => (
                    <option key={m.id} value={m.name}>
                      {m.name}
                    </option>
                  ))}
                </select>
              </label>
            </div>
          ))}
        </div>
      </section>

      <section>
        <h3 className="mb-1 section-title">Websites folder</h3>
        <p className="font-mono text-xs text-parchment">{values.websites_dir}</p>
        <p className="text-xs text-muted">Set LOGOS_SITES_DIR in .env to change it.</p>
      </section>

      <div className="flex items-center justify-end gap-3">
        {message && <span className={`mr-auto text-sm ${message.error ? "text-terracotta" : "text-olive"}`}>{message.text}</span>}
        <button type="submit" className="btn-primary">
          Save
        </button>
      </div>
    </form>
  );
}
