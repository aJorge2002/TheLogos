import { useCallback, useEffect, useMemo, useState, type FormEvent } from "react";
import { api } from "../../api/client";
import type { Runtime, SiteFiles, WorkOrder } from "../../api/types";
import { usePolling } from "../../hooks/usePolling";
import { errorText, formatBytes, formatDuration, relativeTime } from "../../lib/format";
import { ArrowLeftIcon, DesktopIcon, PhoneIcon } from "../icons";
import { EmptyState, Loading, Notice, Status, Tabs, useElapsed } from "../ui";
import { BriefForm } from "./BriefForm";
import { BuildLog } from "./BuildLog";
import { brokenOrder, checksSummary, isLive, openOrder, projectStatus, seconds, toProjects, typicalBuildSeconds, type Project } from "./projects";
import { SitePreview, type Device } from "./SitePreview";

interface Props {
  /** The business whose website is open; null: the brief for a new one. */
  selected: number | null;
  onSelect: (id: number | null) => void;
  runtime: Runtime | null;
  onOpenTranscript: (conversationId: number) => void;
}

/** Web Studio: from a business name to a finished, checked website, and changes to it afterwards. */
export function Studio({ selected, onSelect, runtime, onOpenTranscript }: Props) {
  const load = useCallback(() => Promise.all([api.sites(), api.workOrders({ department: "web_studio" })]), []);
  const { data, error, refresh } = usePolling(load, 2500);
  const projects = useMemo(() => (data ? toProjects(data[0], data[1]) : []), [data]);
  const typical = useMemo(() => (data ? typicalBuildSeconds(data[1]) : null), [data]);
  const project = projects.find((p) => p.id === selected) ?? null;

  if (!data) return <div className="mx-auto w-full max-w-2xl p-6">{error ? <Notice tone="error">{error}</Notice> : <Loading rows={4} />}</div>;
  return (
    <div className="flex min-h-0 flex-1 flex-col md:flex-row">
      <aside aria-label="Websites" className={`shrink-0 overflow-y-auto border-line p-3 md:w-60 md:border-r ${selected !== null ? "max-md:hidden" : "max-md:order-2 max-md:border-t"}`}>
        {projects.length === 0 ? (
          <p className="px-2 py-1 text-xs text-muted">Finished websites will be listed here.</p>
        ) : (
          <ul className="space-y-px">
            {projects.map((p) => {
              const status = projectStatus(p);
              return (
                <li key={p.id}>
                  <button
                    type="button"
                    onClick={() => onSelect(p.id)}
                    aria-current={p.id === selected ? "page" : undefined}
                    className={`w-full rounded-md px-2.5 py-2 text-left ${p.id === selected ? "bg-charcoal" : "hover:bg-charcoal/60"}`}
                  >
                    <span className={`block truncate text-[13px] ${p.id === selected ? "font-medium text-ivory" : "text-parchment"}`}>{p.name}</span>
                    <span className="mt-0.5 flex min-w-0 [&>span]:min-w-0 [&>span]:shrink">
                      <Status tone={status.tone}>
                        <span className="truncate">{status.label}</span>
                      </Status>
                    </span>
                  </button>
                </li>
              );
            })}
          </ul>
        )}
      </aside>
      <div className="min-w-0 flex-1 overflow-y-auto px-4 py-5 sm:px-6 max-md:flex-none max-md:overflow-visible">
        {error && (
          <div className="mb-4">
            <Notice tone="error">{error}</Notice>
          </div>
        )}
        {selected === null ? (
          <BriefForm
            typicalSeconds={typical}
            onBuilt={(orders) => {
              void refresh();
              onSelect(orders[0]?.prospect_id ?? null);
            }}
          />
        ) : project ? (
          <ProjectView key={project.id} project={project} typical={typical} runtime={runtime} refresh={refresh} onBack={() => onSelect(null)} onOpenTranscript={onOpenTranscript} />
        ) : (
          <EmptyState
            title="No website here"
            action={
              <button type="button" className="btn-ghost" onClick={() => onSelect(null)}>
                Start a new one
              </button>
            }
          >
            This business has no website yet, or it was removed from Prospects.
          </EmptyState>
        )}
      </div>
    </div>
  );
}

type View = "preview" | "log" | "files";

function ProjectView({ project, typical, runtime, refresh, onBack, onOpenTranscript }: { project: Project; typical: number | null; runtime: Runtime | null; refresh: () => Promise<void>; onBack: () => void; onOpenTranscript: (id: number) => void }) {
  const { site } = project;
  const live = isLive(project);
  const open = openOrder(project);
  const broken = open ? null : brokenOrder(project);
  const [chosen, setChosen] = useState<View | null>(null);
  const [device, setDevice] = useState<Device>(() => (window.innerWidth < 640 ? "phone" : "desktop"));
  const [message, setMessage] = useState<{ text: string; error: boolean } | null>(null);
  const [shownOrder, setShownOrder] = useState<number | null>(null);
  // Until the user picks a view: the build while there is one to watch, otherwise the website.
  const view: View = chosen ?? (open || !live ? "log" : "preview");
  const status = projectStatus(project);
  const order = project.orders.find((o) => o.id === shownOrder) ?? open ?? project.orders[0] ?? null;
  const elapsed = useElapsed(open?.status === "running" ? open.started_at : null);
  const last = project.orders.find((o) => o.status === "done");
  const took = last && last.attempts === 1 ? seconds(last.started_at, last.finished_at) : null;

  async function act(run: () => Promise<unknown>, done?: string): Promise<boolean> {
    try {
      await run();
      setMessage(done ? { text: done, error: false } : null);
      await refresh();
      return true;
    } catch (e) {
      setMessage({ text: errorText(e), error: true });
      return false;
    }
  }

  const facts = [site?.content.category, live && site?.model, live && site && `updated ${relativeTime(site.updated_at)}`, live && took !== null && !open && `built in ${formatDuration(took)}`].filter(Boolean);
  return (
    <article aria-label={project.name} className="mx-auto max-w-5xl">
      <button type="button" className="mb-3 inline-flex items-center gap-1 text-xs text-muted hover:text-ivory md:hidden" onClick={onBack}>
        <ArrowLeftIcon size={13} /> All websites
      </button>
      <div className="flex flex-wrap items-start gap-x-4 gap-y-3">
        <div className="min-w-0 flex-1 basis-64">
          <h2 className="text-lg leading-tight font-semibold text-ivory">{project.name}</h2>
          <p className="mt-1 flex flex-wrap items-center gap-x-3 gap-y-1 text-xs text-muted">
            <Status tone={status.tone}>{open?.status === "running" ? (open.kind === "revise_site" ? "Making your change" : "Building") : status.label}</Status>
            {elapsed !== null && (
              <span className="tabular-nums">
                {formatDuration(elapsed)}
                {typical !== null && open?.kind === "build_site" && `, usually about ${typical >= 90 ? `${Math.round(typical / 60)}m` : formatDuration(typical)}`}
              </span>
            )}
            <span>{facts.join(", ")}</span>
          </p>
        </div>
        <div className="flex flex-wrap gap-2">
          {open && (
            <button type="button" className="btn-ghost" onClick={() => void act(() => api.orderAction(open.id, "cancel"), live ? "Cancelled. The website is unchanged." : "Cancelled.")}>
              Cancel
            </button>
          )}
          {live && site && !open && (
            <button type="button" className="btn-ghost" title="Start again from the brief. The current version is kept." onClick={() => void act(() => api.rebuildSite(site.id))}>
              Rebuild
            </button>
          )}
          {live && site && (
            <a className="btn-primary" href={api.siteUrl(site.id)} target="_blank" rel="noreferrer">
              Open website
            </a>
          )}
        </div>
      </div>

      <div className="mt-4 space-y-3 empty:hidden">
        {message && (
          <Notice tone={message.error ? "error" : "info"} onDismiss={() => setMessage(null)}>
            {message.text}
          </Notice>
        )}
        {broken && (
          <Notice
            tone={broken.status === "failed" ? "error" : "info"}
            action={
              <button type="button" className="btn-ghost btn-small shrink-0" onClick={() => void act(() => api.orderAction(broken.id, "retry"))}>
                {broken.status === "failed" ? "Try again" : "Continue"}
              </button>
            }
          >
            <span className="line-clamp-4">{broken.error ?? "This build was cancelled."}</span>
            <span className="mt-0.5 block text-xs text-muted">
              {live ? "The website is unchanged. " : ""}Finished phases are kept, so it continues where it stopped.
            </span>
          </Notice>
        )}
        {open && live && <Notice tone="info">The current website stays in place until the new version is finished.</Notice>}
      </div>

      <div className="mt-4 mb-4 flex items-end justify-between gap-3 border-b border-line">
        <Tabs<View>
          label="Website"
          value={view}
          onChange={setChosen}
          tabs={[...(live ? [{ key: "preview" as const, label: "Website" }] : []), { key: "log", label: "Build log" }, ...(site ? [{ key: "files" as const, label: "Files" }] : [])]}
        />
        {view === "preview" && live && (
          <div role="group" aria-label="Preview width" className="mb-1 flex">
            {(["desktop", "phone"] as const).map((d) => (
              <button key={d} type="button" aria-pressed={device === d} aria-label={d === "desktop" ? "Desktop" : "Phone"} title={d === "desktop" ? "Desktop" : "Phone"} onClick={() => setDevice(d)} className={`icon-btn ${device === d ? "bg-charcoal text-ivory" : ""}`}>
                {d === "desktop" ? <DesktopIcon /> : <PhoneIcon />}
              </button>
            ))}
          </div>
        )}
      </div>

      {view === "preview" && live && site && (
        <div className="space-y-4">
          <SitePreview site={site} device={device} />
          <ChangeRequest
            busy={!!open}
            onSend={async (request) => {
              const sent = await act(() => api.reviseSite(site.id, request));
              if (sent) setChosen(null); // back to following the build
              return sent;
            }}
          />
          <SiteNotes project={project} onShowChecks={() => setChosen("log")} />
        </div>
      )}
      {view === "log" &&
        (order ? (
          <div className="space-y-6">
            {typeof order.input.reason === "string" && (
              <p className="text-[13px] text-muted">
                Requested change: <span className="text-parchment">{order.input.reason}</span>
              </p>
            )}
            <BuildLog order={order} orders={project.orders} siteId={site?.id ?? null} runtime={runtime} onOpenTranscript={onOpenTranscript} />
            {project.orders.length > 1 && <History orders={project.orders} shown={order.id} onShow={setShownOrder} />}
          </div>
        ) : (
          <p className="text-[13px] text-muted">This website was made before build logs were kept.</p>
        ))}
      {view === "files" && site && <Files siteId={site.id} version={site.updated_at} onOpenFolder={() => void act(() => api.openSiteFolder(site.id))} />}
    </article>
  );
}

function ChangeRequest({ busy, onSend }: { busy: boolean; onSend: (request: string) => Promise<boolean> }) {
  const [text, setText] = useState("");
  const [sending, setSending] = useState(false);
  async function submit(event: FormEvent) {
    event.preventDefault();
    if (text.trim().length < 3 || busy || sending) return;
    setSending(true);
    if (await onSend(text.trim())) setText("");
    setSending(false);
  }
  return (
    <form onSubmit={submit}>
      <label className="label" htmlFor="ws-change">
        Request a change
      </label>
      <div className="flex gap-2">
        <input
          id="ws-change"
          className="field"
          maxLength={1000}
          placeholder={busy ? "Web Studio is working on this website" : "Make the headline shorter"}
          disabled={busy}
          value={text}
          onChange={(e) => setText(e.target.value)}
        />
        <button type="submit" className="btn-primary shrink-0" disabled={busy || sending || text.trim().length < 3}>
          Make the change
        </button>
      </div>
      <p className="mt-1 text-xs text-muted">Changes the wording, a colour or a photo and leaves the rest as it is. The current version is kept.</p>
    </form>
  );
}

function SiteNotes({ project, onShowChecks }: { project: Project; onShowChecks: () => void }) {
  const content = project.site?.content;
  const checks = content?.checks ?? [];
  const summary = checks.length ? checksSummary(checks) : null;
  const notes = content?.notes ?? [];
  const missing = content?.missing ?? [];
  if (!summary && !notes.length && !missing.length) return null;
  return (
    <section aria-label="About this version" className="space-y-1.5 text-[13px] text-muted">
      {summary && (
        <p className="flex flex-wrap items-center gap-x-3">
          <Status tone={summary.tone}>{summary.text}</Status>
          <button type="button" className="link text-xs" onClick={onShowChecks}>
            See them
          </button>
        </p>
      )}
      {!summary && missing.length > 0 && <p className="text-amber">Still to add: {missing.join(", ")}</p>}
      {missing.length > 0 && <p>Add what is missing in Business, Prospects, then rebuild. It is marked in yellow on the page.</p>}
      {notes.map((n) => (
        <p key={n}>{n}</p>
      ))}
    </section>
  );
}

function History({ orders, shown, onShow }: { orders: WorkOrder[]; shown: number; onShow: (id: number) => void }) {
  return (
    <section aria-label="Earlier work">
      <h3 className="section-title mb-2">All work on this website</h3>
      <ul className="panel divide-y divide-line text-[13px]">
        {orders.map((o) => {
          const took = o.attempts === 1 ? seconds(o.started_at, o.finished_at) : null;
          const tone = o.status === "done" ? "ok" : o.status === "failed" ? "error" : o.status === "running" ? "working" : "idle";
          return (
            <li key={o.id}>
              <button type="button" aria-current={o.id === shown ? "true" : undefined} onClick={() => onShow(o.id)} className={`flex w-full items-center gap-3 px-3.5 py-2 text-left hover:bg-charcoal ${o.id === shown ? "text-ivory" : "text-parchment"}`}>
                <span className="min-w-0 flex-1 truncate">{typeof o.input.reason === "string" ? o.input.reason : o.input.rebuild ? "Rebuilt from the brief" : "First build"}</span>
                <span className="shrink-0 text-xs text-muted tabular-nums max-sm:hidden">
                  {relativeTime(o.created_at)}
                  {took !== null && `, took ${formatDuration(took)}`}
                </span>
                <Status tone={tone}>{{ done: "Done", failed: "Failed", cancelled: "Cancelled", running: "Working", queued: "Queued", waiting_owner: "Waiting" }[o.status]}</Status>
              </button>
            </li>
          );
        })}
      </ul>
    </section>
  );
}

/** "20261224-140233" → a local date and time. */
function versionDate(name: string): string {
  const m = /^(\d{4})(\d\d)(\d\d)-(\d\d)(\d\d)(\d\d)(?:-\d+)?$/.exec(name);
  return m ? new Date(+m[1], +m[2] - 1, +m[3], +m[4], +m[5], +m[6]).toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" }) : name;
}

function Files({ siteId, version, onOpenFolder }: { siteId: number; version: string; onOpenFolder: () => void }) {
  const [files, setFiles] = useState<SiteFiles | null>(null);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    api.siteFiles(siteId).then(setFiles, (e) => setError(errorText(e)));
  }, [siteId, version]);
  if (error) return <Notice tone="error">{error}</Notice>;
  if (!files) return <Loading />;
  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center gap-3">
        <p className="min-w-0 flex-1 font-mono text-xs break-all text-muted">{files.folder}</p>
        <button type="button" className="btn-ghost" onClick={onOpenFolder}>
          Open folder
        </button>
      </div>
      <ul aria-label="Files" className="panel divide-y divide-line text-[13px]">
        {files.files.map((f) => (
          <li key={f.path} className="flex items-center gap-3 px-3.5 py-2">
            {f.viewable ? (
              <a className="link min-w-0 flex-1 truncate font-mono text-xs" href={api.siteUrl(siteId, f.path)} target="_blank" rel="noreferrer">
                {f.path}
              </a>
            ) : (
              <span className="min-w-0 flex-1 truncate font-mono text-xs text-parchment">{f.path}</span>
            )}
            <span className="shrink-0 text-xs text-muted tabular-nums">{formatBytes(f.size_bytes)}</span>
          </li>
        ))}
      </ul>
      {files.versions.length > 0 && (
        <section aria-label="Earlier versions">
          <h3 className="section-title mb-2">Earlier versions</h3>
          <ul className="panel divide-y divide-line text-[13px]">
            {files.versions.map((v) => (
              <li key={v.name} className="flex items-center justify-between gap-3 px-3.5 py-2 text-parchment">
                <span>Replaced {versionDate(v.name)}</span>
                {v.has_page && (
                  <a className="link text-xs" href={api.siteUrl(siteId, `versions/${v.name}/index.html`)} target="_blank" rel="noreferrer">
                    Open
                  </a>
                )}
              </li>
            ))}
          </ul>
        </section>
      )}
    </div>
  );
}
