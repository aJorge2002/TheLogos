import { useCallback, useEffect, useMemo, useState, type FormEvent } from "react";
import { api } from "../api/client";
import type { AgencySettings, Approval, CompanyToday, Department, ModelInfo, OrderStatus, OutreachDraft, Site, WorkOrder } from "../api/types";
import { relativeTime } from "../lib/format";

const errorText = (e: unknown) => (e instanceof Error ? e.message : String(e));

export const DEPARTMENTS: { key: Department; label: string; job: string }[] = [
  { key: "director", label: "Director", job: "Oversees the floor, opens work for the others" },
  { key: "sales", label: "Sales", job: "Qualifies businesses, chases contacts, follow-ups" },
  { key: "web_studio", label: "Web Studio", job: "Business name in, finished website out" },
  { key: "outreach", label: "Outreach", job: "Email drafts you approve and send yourself" },
];

const STATUS: Record<OrderStatus, { label: string; className: string }> = {
  queued: { label: "Queued", className: "border-line text-muted" },
  running: { label: "Working", className: "border-bronze text-bronze-bright" },
  waiting_owner: { label: "Waiting for you", className: "border-amber text-amber" },
  done: { label: "Done", className: "border-olive/60 text-olive" },
  failed: { label: "Failed", className: "border-terracotta text-terracotta" },
  cancelled: { label: "Cancelled", className: "border-line text-muted" },
};

/** Repeats ``load`` every ``ms`` while mounted. */
function usePolling<T>(load: () => Promise<T>, ms: number): { data: T | null; error: string | null; refresh: () => Promise<void> } {
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState<string | null>(null);
  const refresh = useCallback(async () => {
    try {
      setData(await load());
      setError(null);
    } catch (e) {
      setError(errorText(e));
    }
  }, [load]);
  useEffect(() => {
    void refresh();
    const timer = window.setInterval(() => void refresh(), ms);
    return () => window.clearInterval(timer);
  }, [refresh, ms]);
  return { data, error, refresh };
}

function StatusChip({ status }: { status: OrderStatus }) {
  const s = STATUS[status];
  return <span className={`shrink-0 rounded-full border px-2 py-0.5 text-[11px] ${s.className}`}>{s.label}</span>;
}

// --- Floor -------------------------------------------------------------------------------------------

/** The company at a glance: one column per department, work orders with live progress and handoffs. */
export function Floor({ onOpenTab }: { onOpenTab: (tab: "outreach" | "webstudio" | "prospects") => void }) {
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

  if (!data) return <p className="text-sm text-muted">{error ?? "Loading…"}</p>;
  const [floor, approvals] = data;
  const byId = new Map(floor.orders.map((o) => [o.id, o]));

  return (
    <div className="space-y-4">
      <p className="text-sm text-parchment">
        Your agency at work. Departments work side by side and hand work to each other; anything that would be sent waits for you.
        {!floor.running && <span className="ml-1 text-amber">The departments are not running — restart The Logos.</span>}
      </p>
      {(floor.waiting_owner.length > 0 || floor.drafts_waiting > 0) && (
        <section aria-label="Waiting for you" className="rounded-md border border-amber/50 bg-amber/5 px-3 py-2">
          <h3 className="smallcaps mb-1 text-sm text-amber">Waiting for you</h3>
          <ul className="space-y-1 text-sm">
            {floor.waiting_owner.map((o) => (
              <li key={o.id} className="flex flex-wrap items-center gap-2">
                <span className="text-ivory">
                  {o.department_label} · {o.prospect_name}
                </span>
                <span className="text-xs text-muted">{o.progress}</span>
                {o.department === "outreach" ? (
                  <button type="button" className="btn-ghost ml-auto py-0.5 text-xs" onClick={() => onOpenTab("outreach")}>
                    Review draft
                  </button>
                ) : (
                  <button type="button" className="btn-ghost ml-auto py-0.5 text-xs" onClick={() => void act(() => api.orderAction(o.id, "resolve"))}>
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
            <section key={d.key} aria-label={d.label} className="flex min-w-0 flex-col rounded-md border border-line bg-ash">
              <header className="border-b border-line px-3 py-2">
                <div className="flex items-baseline justify-between gap-2">
                  <h3 className="font-serif text-base text-ivory">{d.label}</h3>
                  {status && status.auto_handoff === false && <span className="text-[11px] text-muted">hand-off off</span>}
                </div>
                <p className="text-xs text-muted">{d.job}</p>
                {status && (
                  <p className="mt-1 text-xs text-parchment">
                    {status.counts.queued} queued · {status.counts.running} working · {status.counts.waiting_owner} waiting · {status.counts.done} done today
                  </p>
                )}
              </header>
              <div className="space-y-2 p-2">
                {orders.length === 0 && <p className="px-1 py-2 text-xs text-muted">Nothing on the desk.</p>}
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
                    onOpenTab={onOpenTab}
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

function OrderCard({
  order,
  parent,
  handedTo,
  stuck,
  highlighted,
  approvals,
  onFocus,
  onAct,
  onOpenTab,
}: {
  order: WorkOrder;
  parent?: WorkOrder;
  handedTo: WorkOrder[];
  stuck: boolean;
  highlighted: boolean;
  approvals: Approval[];
  onFocus: (id: number | null) => void;
  onAct: (run: () => Promise<unknown>) => Promise<void>;
  onOpenTab: (tab: "outreach" | "webstudio" | "prospects") => void;
}) {
  const open = order.status === "queued" || order.status === "running" || order.status === "waiting_owner";
  return (
    <article
      id={`order-${order.id}`}
      aria-label={`${order.department_label} · ${order.prospect_name ?? order.kind_label}`}
      className={`rounded border px-2.5 py-2 text-sm transition-colors ${highlighted ? "border-bronze bg-bronze/10" : "border-line bg-obsidian/40"}`}
    >
      <div className="flex items-start justify-between gap-2">
        <div className="min-w-0">
          <p className="truncate text-ivory">{order.prospect_name ?? "The company"}</p>
          <p className="text-xs text-muted">{order.kind_label}</p>
        </div>
        <StatusChip status={order.status} />
      </div>
      {order.progress && open && (
        <p className="mt-1 text-xs text-parchment" aria-live="polite">
          {order.department_label} · {order.prospect_name} · {order.progress}
        </p>
      )}
      {order.status === "done" && order.progress && <p className="mt-1 text-xs text-muted">{order.progress}</p>}
      {stuck && <p className="mt-1 text-xs text-amber">Working for a long time — it may be stuck.</p>}
      {order.error && order.status === "failed" && <p className="mt-1 text-xs text-terracotta">{order.error}</p>}
      {order.not_before && order.status === "queued" && <p className="mt-1 text-xs text-muted">Due {order.not_before}</p>}
      {(parent || handedTo.length > 0) && (
        <p className="mt-1 flex flex-wrap gap-x-2 text-[11px] text-muted">
          {parent && (
            <button type="button" className="hover:text-ivory" onMouseEnter={() => onFocus(parent.id)} onMouseLeave={() => onFocus(null)} onClick={() => document.getElementById(`order-${parent.id}`)?.scrollIntoView({ behavior: "smooth", block: "center" })}>
              ← from {parent.department_label}
              {order.input.sent_back ? " (sent back)" : ""}
            </button>
          )}
          {handedTo.map((c) => (
            <button key={c.id} type="button" className="hover:text-ivory" onMouseEnter={() => onFocus(c.id)} onMouseLeave={() => onFocus(null)} onClick={() => document.getElementById(`order-${c.id}`)?.scrollIntoView({ behavior: "smooth", block: "center" })}>
              → {c.department_label}
            </button>
          ))}
        </p>
      )}
      {approvals.map((approval) => (
        <div key={approval.id} className="mt-2 rounded border border-amber/60 bg-amber/5 px-2 py-1.5" role="group" aria-label="Approval request">
          <p className="text-xs text-amber">
            Wants to use <span className="font-mono">{approval.tool}</span> — {approval.reason}
          </p>
          <div className="mt-1 flex justify-end gap-2">
            <button type="button" className="btn-ghost py-0.5 text-xs" onClick={() => void onAct(() => api.decideApproval(approval.id, false))}>
              Deny
            </button>
            <button type="button" className="btn-primary py-0.5 text-xs" onClick={() => void onAct(() => api.decideApproval(approval.id, true))}>
              Approve
            </button>
          </div>
        </div>
      ))}
      <div className="mt-1.5 flex flex-wrap justify-end gap-1.5 empty:hidden">
        {(order.status === "failed" || order.status === "cancelled") && (
          <button type="button" className="btn-primary py-0.5 text-xs" onClick={() => void onAct(() => api.orderAction(order.id, "retry"))}>
            Retry
          </button>
        )}
        {order.status === "waiting_owner" && order.department === "outreach" && (
          <button type="button" className="btn-primary py-0.5 text-xs" onClick={() => onOpenTab("outreach")}>
            Review draft
          </button>
        )}
        {order.status === "waiting_owner" && order.department !== "outreach" && (
          <button type="button" className="btn-primary py-0.5 text-xs" onClick={() => void onAct(() => api.orderAction(order.id, "resolve"))}>
            Done
          </button>
        )}
        {order.status === "done" && order.department === "web_studio" && (
          <button type="button" className="btn-ghost py-0.5 text-xs" onClick={() => onOpenTab("webstudio")}>
            See site
          </button>
        )}
        {open && (
          <button type="button" className="btn-ghost py-0.5 text-xs" onClick={() => void onAct(() => api.orderAction(order.id, "cancel"))}>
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
        <h3 className="smallcaps text-sm text-bronze">Departments</h3>
        <button type="button" className="text-xs text-muted underline underline-offset-2 hover:text-ivory" onClick={onOpenFloor}>
          Open the Floor
        </button>
      </div>
      <ul className="grid gap-2 sm:grid-cols-2">
        {company.departments.map((d) => (
          <li key={d.key} className="rounded-md border border-line px-3 py-2">
            <p className="text-sm text-ivory">{d.label}</p>
            <p className="text-xs text-muted">
              {d.working_on ? `Working: ${d.working_on.prospect_name ?? d.working_on.kind_label} — ${d.working_on.progress || "starting"}` : d.counts.queued ? `${d.counts.queued} queued` : "Idle"}
              {d.counts.done > 0 && ` · ${d.counts.done} done today`}
              {d.counts.failed > 0 && <span className="text-terracotta"> · {d.counts.failed} failed</span>}
            </p>
          </li>
        ))}
      </ul>
      {(company.waiting_owner.length > 0 || company.drafts_waiting > 0) && (
        <p className="mt-2 text-sm text-amber">
          {company.drafts_waiting > 0 && `${company.drafts_waiting} outreach draft${company.drafts_waiting === 1 ? "" : "s"} to review. `}
          {company.waiting_owner.filter((o) => o.department !== "outreach").map((o) => `${o.prospect_name}: ${o.progress}`).join(" · ")}
        </p>
      )}
    </section>
  );
}

// --- Web Studio --------------------------------------------------------------------------------------

export function WebStudio() {
  const load = useCallback(() => Promise.all([api.sites(), api.workOrders({ department: "web_studio" })]), []);
  const { data, error, refresh } = usePolling(load, 3000);
  const [names, setNames] = useState("");
  const [message, setMessage] = useState<{ text: string; error: boolean } | null>(null);

  async function build(event: FormEvent) {
    event.preventDefault();
    const list = names
      .split("\n")
      .map((n) => n.trim())
      .filter(Boolean);
    if (list.length === 0) return;
    try {
      for (const name of list) await api.buildSite(name);
      setNames("");
      setMessage({ text: list.length === 1 ? `Web Studio is building a site for ${list[0]}.` : `Web Studio is building ${list.length} sites, one after another.`, error: false });
      await refresh();
    } catch (e) {
      setMessage({ text: errorText(e), error: true });
    }
  }

  async function act(run: () => Promise<unknown>, done?: string) {
    try {
      await run();
      if (done) setMessage({ text: done, error: false });
      await refresh();
    } catch (e) {
      setMessage({ text: errorText(e), error: true });
    }
  }

  const [sites, orders] = data ?? [[], []];
  const queue = orders.filter((o) => o.status === "queued" || o.status === "running" || o.status === "waiting_owner" || o.status === "failed");

  return (
    <div className="space-y-5">
      <form onSubmit={build} className="rounded-md border border-line bg-ash p-3" aria-label="Build a website">
        <label className="label" htmlFor="ws-name">
          Business name
        </label>
        <div className="flex flex-col gap-2 sm:flex-row">
          <textarea
            id="ws-name"
            rows={names.includes("\n") ? Math.min(6, names.split("\n").length) : 1}
            className="field min-h-0 resize-none py-1.5 text-sm"
            placeholder="e.g. Crumb & Co Bakery  (one per line for several)"
            value={names}
            onChange={(e) => setNames(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === "Enter" && !e.shiftKey) {
                e.preventDefault();
                e.currentTarget.form?.requestSubmit();
              }
            }}
          />
          <button type="submit" className="btn-primary shrink-0 py-1.5" disabled={!names.trim()}>
            Build
          </button>
        </div>
        <p className="mt-1.5 text-xs text-muted">
          Web Studio works out the trade, picks a design from your references, writes honest copy, makes four photos and builds the page (about 3–5
          minutes each). Then Outreach drafts the email. Shift+Enter for another line.
        </p>
      </form>
      {message && (
        <p role="status" className={`text-sm ${message.error ? "text-terracotta" : "text-olive"}`}>
          {message.text}
        </p>
      )}
      {error && <p className="text-sm text-terracotta">{error}</p>}

      {queue.length > 0 && (
        <section aria-label="Queue">
          <h3 className="smallcaps mb-2 text-sm text-bronze">In the studio</h3>
          <ul className="space-y-1.5">
            {queue.map((o) => (
              <li key={o.id} className="flex flex-wrap items-center gap-2 rounded border border-line px-3 py-1.5 text-sm">
                <span className="text-ivory">{o.prospect_name}</span>
                <span className="text-xs text-muted">{o.status === "failed" ? o.error : o.progress || (o.status === "queued" ? "Waiting its turn" : "")}</span>
                <span className="ml-auto flex items-center gap-2">
                  <StatusChip status={o.status} />
                  {o.status === "failed" ? (
                    <button type="button" className="btn-ghost py-0.5 text-xs" onClick={() => void act(() => api.orderAction(o.id, "retry"))}>
                      Retry
                    </button>
                  ) : (
                    <button type="button" className="btn-ghost py-0.5 text-xs" onClick={() => void act(() => api.orderAction(o.id, "cancel"))}>
                      Cancel
                    </button>
                  )}
                </span>
              </li>
            ))}
          </ul>
        </section>
      )}

      <section aria-label="Sites">
        <h3 className="smallcaps mb-2 text-sm text-bronze">Sites</h3>
        {!data ? (
          <p className="text-sm text-muted">Loading…</p>
        ) : sites.length === 0 ? (
          <p className="text-sm text-muted">No sites yet — type a business name above and press Build.</p>
        ) : (
          <div className="grid gap-3 sm:grid-cols-2">
            {sites.map((site) => (
              <SiteCard key={site.id} site={site} onAct={act} />
            ))}
          </div>
        )}
      </section>
    </div>
  );
}

function SiteCard({ site, onAct }: { site: Site; onAct: (run: () => Promise<unknown>, done?: string) => Promise<void> }) {
  const preview = site.content.previews?.desktop;
  const ready = site.status === "ready";
  return (
    <article className="overflow-hidden rounded-md border border-line bg-ash" aria-label={site.prospect_name}>
      {ready && preview ? (
        <a href={api.siteUrl(site.id)} target="_blank" rel="noreferrer" className="block aspect-[16/10] overflow-hidden bg-charcoal">
          <img src={`${api.siteUrl(site.id, preview)}?v=${encodeURIComponent(site.updated_at)}`} alt={`Preview of the ${site.prospect_name} website`} className="w-full object-cover object-top" />
        </a>
      ) : (
        <div className="grid aspect-[16/10] place-items-center bg-charcoal text-xs text-muted">{ready ? "No preview image" : site.building?.progress || "Building…"}</div>
      )}
      <div className="space-y-2 p-3">
        <div className="flex items-baseline justify-between gap-2">
          <h4 className="truncate text-ivory">{site.prospect_name}</h4>
          <span className="shrink-0 text-xs text-muted">{site.content.category}</span>
        </div>
        <p className="text-xs text-parchment">“{site.content.hero_headline}”</p>
        <p className="text-xs text-muted">
          {site.theme && `${site.theme} theme · `}
          {site.model && `${site.model} · `}
          {relativeTime(site.updated_at)}
        </p>
        {site.content.notes && site.content.notes.length > 0 && (
          <ul className="list-disc space-y-0.5 pl-4 text-xs text-muted">
            {site.content.notes.map((n) => (
              <li key={n}>{n}</li>
            ))}
          </ul>
        )}
        {site.content.missing && site.content.missing.length > 0 && <p className="text-xs text-amber">Missing: {site.content.missing.join(", ")}</p>}
        <div className="flex flex-wrap gap-1.5 pt-1">
          <a className="btn-primary py-0.5 text-xs" href={api.siteUrl(site.id)} target="_blank" rel="noreferrer">
            Open site
          </a>
          <button type="button" className="btn-ghost py-0.5 text-xs" onClick={() => void onAct(() => api.openSiteFolder(site.id), `Opened ${site.folder}`)} title={site.folder}>
            Open folder
          </button>
          <button
            type="button"
            className="btn-ghost py-0.5 text-xs"
            disabled={!!site.building}
            onClick={() => void onAct(() => api.rebuildSite(site.id), `Rebuilding ${site.prospect_name}; the current version is kept in versions/.`)}
          >
            {site.building ? "Rebuilding…" : "Rebuild"}
          </button>
        </div>
      </div>
    </article>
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

  if (!data) return <p className="text-sm text-muted">{error ?? "Loading…"}</p>;
  const [drafts, sites] = data;
  const open = drafts.filter((d) => d.status === "draft" || d.status === "approved");
  const sent = drafts.filter((d) => d.status === "sent");
  const siteFor = (d: OutreachDraft) => sites.find((s) => s.id === d.site_id);

  return (
    <div className="space-y-5">
      <p className="text-sm text-parchment">
        The Logos never sends anything. Review each draft, approve it, copy it into your email with the preview attached, send it yourself, then mark it sent —
        Sales schedules the follow-up.
      </p>
      {message && (
        <p role="status" className={`text-sm ${message.error ? "text-terracotta" : "text-olive"}`}>
          {message.text}
        </p>
      )}
      <section aria-label="Drafts to review" className="space-y-3">
        <h3 className="smallcaps text-sm text-bronze">To review</h3>
        {open.length === 0 && <p className="text-sm text-muted">No drafts waiting. Outreach writes one after Web Studio finishes a site.</p>}
        {open.map((d) => (
          <DraftCard key={`${d.id}-${d.updated_at}`} draft={d} site={siteFor(d)} onAct={act} />
        ))}
      </section>
      <section aria-label="Sent">
        <h3 className="smallcaps mb-2 text-sm text-bronze">Sent</h3>
        {sent.length === 0 ? (
          <p className="text-sm text-muted">Nothing marked sent yet.</p>
        ) : (
          <ul className="space-y-1">
            {sent.map((d) => (
              <li key={d.id} className="flex flex-wrap items-baseline gap-2 text-sm">
                <span className="text-ivory">{d.prospect_name}</span>
                <span className="text-xs text-muted">
                  {d.kind === "follow_up" ? "Follow-up" : "First email"} · “{d.subject}” · {d.sent_at ? relativeTime(d.sent_at) : ""}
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
  try {
    await navigator.clipboard.writeText(text);
  } catch {
    // Clipboard blocked (e.g. plain http on the phone): select the text by hand instead.
    window.prompt("Copy this:", text);
  }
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
    <article className="rounded-md border border-line bg-ash p-3" aria-label={`Draft for ${draft.prospect_name}`}>
      <div className="mb-2 flex flex-wrap items-baseline justify-between gap-2">
        <h4 className="text-ivory">
          {draft.prospect_name} <span className="text-xs text-muted">· {draft.kind === "follow_up" ? "follow-up" : "first email"}</span>
        </h4>
        <span className={`text-xs ${draft.status === "approved" ? "text-olive" : "text-amber"}`}>{draft.status === "approved" ? "Approved — ready to send" : "Draft"}</span>
      </div>
      <p className="mb-2 text-xs text-muted">To: {draft.prospect_email || <span className="text-amber">no email address yet — add it in Prospects</span>}</p>
      <label className="label" htmlFor={`subject-${draft.id}`}>
        Subject
      </label>
      <input id={`subject-${draft.id}`} className="field mb-2 py-1 text-sm" value={subject} onChange={(e) => setSubject(e.target.value)} />
      <label className="label" htmlFor={`body-${draft.id}`}>
        Email
      </label>
      <textarea id={`body-${draft.id}`} className="field min-h-56 py-1.5 font-sans text-sm" value={body} onChange={(e) => setBody(e.target.value)} />
      <p className={`mt-1 text-xs ${words > 150 ? "text-amber" : "text-muted"}`}>
        {words} words before the footer{placeholders && <span className="text-amber"> · fill in the [Add …] placeholders before approving</span>}
      </p>
      {site && (
        <p className="mt-1 text-xs text-muted">
          Attach: <span className="font-mono">{preview ? `${site.folder}\\${preview}` : "(no preview image)"}</span> ·{" "}
          <a className="underline underline-offset-2 hover:text-ivory" href={api.siteUrl(site.id)} target="_blank" rel="noreferrer">
            open site
          </a>
        </p>
      )}
      <div className="mt-2 flex flex-wrap justify-end gap-1.5">
        {confirmDiscard ? (
          <>
            <span className="mr-auto text-xs text-terracotta">Discard this draft? The business stays in Prospects.</span>
            <button type="button" className="btn-ghost py-0.5 text-xs" onClick={() => setConfirmDiscard(false)}>
              Keep
            </button>
            <button type="button" className="btn-danger py-0.5 text-xs" onClick={() => void onAct(() => api.draftAction(draft.id, "discard"), "Draft discarded.")}>
              Discard
            </button>
          </>
        ) : (
          <button type="button" className="btn-ghost mr-auto py-0.5 text-xs" onClick={() => setConfirmDiscard(true)}>
            Discard
          </button>
        )}
        {site && (
          <button type="button" className="btn-ghost py-0.5 text-xs" onClick={() => void onAct(() => api.openSiteFolder(site.id))}>
            Open folder
          </button>
        )}
        <button type="button" className="btn-ghost py-0.5 text-xs" onClick={() => void copy(subject)}>
          Copy subject
        </button>
        <button type="button" className="btn-ghost py-0.5 text-xs" onClick={() => void copy(body)}>
          Copy email
        </button>
        {changed && (
          <button type="button" className="btn-ghost py-0.5 text-xs" onClick={() => void onAct(() => api.editDraft(draft.id, { subject, body }), "Saved.")}>
            Save changes
          </button>
        )}
        {draft.status === "draft" && !changed && (
          <button type="button" className="btn-primary py-0.5 text-xs" onClick={() => void onAct(() => api.draftAction(draft.id, "approve"), "Approved. Copy it into your email, send it, then mark it sent.")}>
            Approve
          </button>
        )}
        {draft.status === "approved" && !changed && (
          <button type="button" className="btn-primary py-0.5 text-xs" onClick={() => void onAct(() => api.draftAction(draft.id, "sent"), `Marked sent. ${draft.prospect_name} is now Contacted; the follow-up is scheduled.`)}>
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

  if (!values) return <p className="text-sm text-muted">{message?.text ?? "Loading…"}</p>;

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
      <input id={`agency-${key}`} className="field py-1 text-sm" value={values[key]} onChange={(e) => setValues({ ...values, [key]: e.target.value })} />
      {hint && <p className="mt-0.5 text-xs text-muted">{hint}</p>}
    </div>
  );

  return (
    <form onSubmit={save} className="space-y-5" aria-label="Business settings">
      <section className="grid gap-3 sm:grid-cols-2">
        <h3 className="smallcaps text-sm text-bronze sm:col-span-2">Your agency (used by Outreach)</h3>
        {text("owner_name", "Your name")}
        {text("agency_name", "Agency name", "Also the “Site by …” credit on each site.")}
        {text("reply_email", "Reply email")}
        {text("postal_address", "Postal address", "Required in commercial email; it goes in every draft's footer.")}
        <div className="sm:col-span-2">
          <label className="label" htmlFor="agency-offer">
            Offer
          </label>
          <textarea id="agency-offer" className="field min-h-16 py-1 text-sm" value={values.offer} onChange={(e) => setValues({ ...values, offer: e.target.value })} />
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
            className="field py-1 text-sm"
            value={values.follow_up_days}
            onChange={(e) => setValues({ ...values, follow_up_days: Number(e.target.value) || 7 })}
          />
        </div>
      </section>

      <section>
        <h3 className="smallcaps mb-2 text-sm text-bronze">Departments</h3>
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
        <h3 className="smallcaps mb-1 text-sm text-bronze">Websites folder</h3>
        <p className="font-mono text-xs text-parchment">{values.websites_dir}</p>
        <p className="text-xs text-muted">Set LOGOS_SITES_DIR in .env to change it.</p>
      </section>

      <div className="flex items-center justify-end gap-3">
        {message && <span className={`mr-auto text-sm ${message.error ? "text-terracotta" : "text-olive"}`}>{message.text}</span>}
        <button type="submit" className="btn-primary py-1">
          Save
        </button>
      </div>
    </form>
  );
}
