import { useCallback, useEffect, useRef, useState, type FormEvent } from "react";
import { api } from "../api/client";
import type { BusinessToday, Prospect, ProspectStage } from "../api/types";
import { errorText, relativeTime } from "../lib/format";
import type { BusinessTab } from "../lib/route";
import { CompanySettings, DepartmentsToday, Floor, Outreach } from "./Company";
import { Markdown } from "./Markdown";
import { OPEN_PLANS_EVENT } from "./ToolCallCard";
import { EmptyState, Loading, Notice, Tabs } from "./ui";

export const STAGES: { key: ProspectStage; label: string }[] = [
  { key: "found", label: "Found" },
  { key: "site_built", label: "Site built" },
  { key: "contacted", label: "Contacted" },
  { key: "replied", label: "Replied" },
  { key: "won", label: "Won" },
  { key: "lost", label: "Lost" },
];
const STAGE_LABEL = Object.fromEntries(STAGES.map((s) => [s.key, s.label])) as Record<ProspectStage, string>;

export const BUSINESS_TABS: { key: BusinessTab; label: string }[] = [
  { key: "floor", label: "Floor" },
  { key: "today", label: "Today" },
  { key: "prospects", label: "Prospects" },
  { key: "outreach", label: "Outreach" },
  { key: "settings", label: "Settings" },
];

interface PageProps {
  tab: BusinessTab;
  onTab: (tab: BusinessTab) => void;
  /** Open a business's website in Web Studio. */
  onOpenSite: (prospectId: number) => void;
}

/** Agora: the business. The departments' floor, today, prospects, outreach and the agency's settings. */
export function BusinessPage({ tab, onTab, onOpenSite }: PageProps) {
  const [selected, setSelected] = useState<number | null>(null);
  const openProspect = (id: number) => {
    setSelected(id);
    onTab("prospects");
  };
  return (
    <section aria-label="Business" className="flex min-h-0 flex-1 flex-col">
      <div className="shrink-0 border-b border-line px-4 sm:px-6">
        <Tabs label="Business" tabs={BUSINESS_TABS} value={tab} onChange={onTab} />
      </div>
      <div className="min-h-0 flex-1 overflow-y-auto px-4 py-5 sm:px-6">
        <div className={tab === "floor" ? "" : tab === "prospects" ? "mx-auto max-w-5xl" : "mx-auto max-w-3xl"}>
          {tab === "floor" && <Floor onOpenOutreach={() => onTab("outreach")} onOpenSite={onOpenSite} />}
          {tab === "today" && <Today onOpenProspect={openProspect} onOpenFloor={() => onTab("floor")} />}
          {tab === "prospects" && <ProspectsTab selected={selected} onSelect={setSelected} onOpenSite={onOpenSite} />}
          {tab === "outreach" && <Outreach />}
          {tab === "settings" && <CompanySettings />}
        </div>
      </div>
    </section>
  );
}

// --- Today -----------------------------------------------------------------------------------------

function Today({ onOpenProspect, onOpenFloor }: { onOpenProspect: (id: number) => void; onOpenFloor: () => void }) {
  const [today, setToday] = useState<BusinessToday | null>(null);
  const [error, setError] = useState<string | null>(null);

  const refresh = useCallback(async () => {
    try {
      setToday(await api.businessToday());
    } catch (e) {
      setError(errorText(e));
    }
  }, []);

  useEffect(() => {
    void refresh();
    const timer = window.setInterval(() => void refresh(), 5000);
    return () => window.clearInterval(timer);
  }, [refresh]);

  const openPlans = () => window.dispatchEvent(new Event(OPEN_PLANS_EVENT));

  async function setUpBriefing() {
    try {
      await api.setUpBriefing();
      openPlans();
    } catch (e) {
      setError(errorText(e));
    }
  }

  if (!today) return error ? <Notice tone="error">{error}</Notice> : <Loading />;
  const briefing = today.briefing;

  return (
    <div className="space-y-6">
      <p className="text-lg font-semibold text-ivory">
        {new Date(`${today.date}T12:00:00`).toLocaleDateString(undefined, { weekday: "long", day: "numeric", month: "long" })}
      </p>

      <section aria-label="Daily briefing" className="panel px-4 py-3">
        <h3 className="mb-1 section-title">Daily briefing</h3>
        {!briefing && (
          <div className="flex flex-wrap items-center justify-between gap-3">
            <p className="text-sm text-parchment">
              Each weekday at 08:00 The Logos checks your follow-ups and notes and writes you a short briefing. You review the plan before it runs.
            </p>
            <button type="button" className="btn-primary" onClick={() => void setUpBriefing()}>
              Set up daily briefing
            </button>
          </div>
        )}
        {briefing && !briefing.latest && (
          <div className="flex flex-wrap items-center justify-between gap-3">
            <p className="text-sm text-parchment">
              {briefing.plan.status === "proposed"
                ? "Your daily briefing is waiting for your review."
                : briefing.plan.status === "running" || briefing.plan.status === "waiting"
                  ? "Your briefing is being written…"
                  : `First briefing ${briefing.plan.next_run_at ? relativeTime(briefing.plan.next_run_at) : "soon"}.`}
            </p>
            <button type="button" className="btn-ghost" onClick={openPlans}>
              {briefing.plan.status === "proposed" ? "Review in Plans" : "Open Plans"}
            </button>
          </div>
        )}
        {briefing?.latest && (
          <>
            <Markdown text={briefing.latest.text} />
            <p className="mt-2 flex items-center justify-between text-xs text-muted">
              <span>Written {briefing.latest.at ? relativeTime(briefing.latest.at) : ""}. {briefing.plan.schedule_text}.</span>
              <button type="button" className="underline underline-offset-2 hover:text-ivory" onClick={openPlans}>
                Change or run again
              </button>
            </p>
          </>
        )}
      </section>

      <section aria-label="Pipeline">
        <h3 className="mb-2 section-title">Pipeline</h3>
        <dl className="panel grid grid-cols-3 py-2 sm:grid-cols-6">
          {STAGES.map((s) => (
            <div key={s.key} className="flex flex-col-reverse px-4 py-1">
              <dt className="text-xs text-muted">{s.label}</dt>
              <dd className={`text-[15px] tabular-nums ${today.pipeline[s.key] ? "text-ivory" : "text-muted"}`}>{today.pipeline[s.key]}</dd>
            </div>
          ))}
        </dl>
      </section>

      {today.company && <DepartmentsToday company={today.company} onOpenFloor={onOpenFloor} />}

      <ProspectList title="Follow-ups due" empty="Nothing due today." prospects={today.due} onOpen={onOpenProspect} />
      {today.replied.length > 0 && <ProspectList title="Replied, waiting for you" empty="" prospects={today.replied} onOpen={onOpenProspect} />}

      {today.plans_attention > 0 && (
        <button type="button" className="btn-ghost w-full justify-center" onClick={openPlans}>
          {today.plans_attention} plan{today.plans_attention === 1 ? " needs" : "s need"} you. Open Plans
        </button>
      )}
      {error && <p className="text-sm text-terracotta">{error}</p>}
    </div>
  );
}

function ProspectList({ title, empty, prospects, onOpen }: { title: string; empty: string; prospects: Prospect[]; onOpen: (id: number) => void }) {
  return (
    <section aria-label={title}>
      <h3 className="mb-2 section-title">{title}</h3>
      {prospects.length === 0 ? (
        <p className="text-sm text-muted">{empty}</p>
      ) : (
        <ul className="space-y-1">
          {prospects.map((p) => (
            <li key={p.id}>
              <button type="button" className="flex w-full items-baseline justify-between gap-3 rounded px-2 py-1 text-left hover:bg-charcoal" onClick={() => onOpen(p.id)}>
                <span className="text-sm text-ivory">{p.name}</span>
                <span className="truncate text-xs text-muted">
                  {p.next_action || STAGE_LABEL[p.stage]}
                  {p.follow_up_on && ` (${p.follow_up_on})`}
                </span>
              </button>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}

// --- Prospects -------------------------------------------------------------------------------------

function ProspectsTab({ selected, onSelect, onOpenSite }: { selected: number | null; onSelect: (id: number | null) => void; onOpenSite: (id: number) => void }) {
  const [prospects, setProspects] = useState<Prospect[] | null>(null);
  const [query, setQuery] = useState("");
  const [stage, setStage] = useState("");
  const [due, setDue] = useState(false);
  const [noWebsite, setNoWebsite] = useState(false);
  const [adding, setAdding] = useState(false);
  const [message, setMessage] = useState<{ text: string; error: boolean } | null>(null);
  const [chosen, setChosen] = useState<Set<number>>(new Set());
  const [pasting, setPasting] = useState(false);
  const [imported, setImported] = useState<number[]>([]);
  const fileInput = useRef<HTMLInputElement>(null);

  async function assign(kind: "build_site" | "draft_email", ids: number[]) {
    try {
      const orders = await api.assignWork(kind === "build_site" ? "web_studio" : "outreach", kind, ids);
      setChosen(new Set());
      setMessage({
        text: `${kind === "build_site" ? "Web Studio" : "Outreach"} took ${orders.length} order${orders.length === 1 ? "" : "s"}. Follow the work on the Floor.`,
        error: false,
      });
    } catch (e) {
      setMessage({ text: errorText(e), error: true });
    }
  }

  const refresh = useCallback(async () => {
    try {
      setProspects(await api.prospects({ q: query, stage: stage || undefined, due, without_website: noWebsite }));
    } catch (e) {
      setMessage({ text: errorText(e), error: true });
    }
  }, [query, stage, due, noWebsite]);

  useEffect(() => {
    const timer = window.setTimeout(() => void refresh(), 200);
    return () => window.clearTimeout(timer);
  }, [refresh]);

  async function importText(text: string) {
    try {
      const result = await api.importProspects(text);
      setImported(result.ids ?? []);
      setPasting(false);
      setMessage({
        text: `Added ${result.added}, skipped ${result.skipped} (already here or no name).${result.errors.length ? ` ${result.errors.join(" ")}` : ""}`,
        error: false,
      });
      await refresh();
    } catch (e) {
      setMessage({ text: errorText(e), error: true });
    }
  }

  async function importFile(file: File) {
    try {
      const result = await api.importProspects(await file.text());
      setImported(result.ids ?? []);
      setMessage({
        text: `Imported ${result.added}, skipped ${result.skipped} (duplicates or no name).${result.errors.length ? ` ${result.errors.join(" ")}` : ""}`,
        error: false,
      });
      await refresh();
    } catch (e) {
      setMessage({ text: errorText(e), error: true });
    }
  }

  if (selected !== null) {
    return (
      <ProspectDetail
        id={selected}
        onBack={() => {
          onSelect(null);
          void refresh();
        }}
      />
    );
  }

  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center gap-2">
        <input className="field max-w-56" placeholder="Search" value={query} onChange={(e) => setQuery(e.target.value)} aria-label="Search prospects" />
        <select className="field w-auto" value={stage} onChange={(e) => setStage(e.target.value)} aria-label="Stage">
          <option value="">All stages</option>
          {STAGES.map((s) => (
            <option key={s.key} value={s.key}>
              {s.label}
            </option>
          ))}
        </select>
        <label className="flex items-center gap-1 text-xs text-parchment">
          <input type="checkbox" checked={due} onChange={(e) => setDue(e.target.checked)} /> Due
        </label>
        <label className="flex items-center gap-1 text-xs text-parchment">
          <input type="checkbox" checked={noWebsite} onChange={(e) => setNoWebsite(e.target.checked)} /> No website
        </label>
        <span className="ml-auto flex gap-2">
          <button type="button" className="btn-ghost" onClick={() => setPasting(true)} title="Paste a table from ChatGPT, a website or a spreadsheet">
            Paste a list
          </button>
          <button type="button" className="btn-ghost" onClick={() => fileInput.current?.click()} title="CSV with a name column; also category, address, phone, email, website">
            Import CSV
          </button>
          <input
            ref={fileInput}
            type="file"
            accept=".csv,text/csv"
            className="hidden"
            aria-label="CSV file"
            onChange={(e) => {
              const file = e.target.files?.[0];
              if (file) void importFile(file);
              e.target.value = "";
            }}
          />
          <button type="button" className="btn-primary" onClick={() => setAdding(true)}>
            Add prospect
          </button>
        </span>
      </div>

      {message && (
        <Notice tone={message.error ? "error" : "ok"} onDismiss={() => setMessage(null)}>
          {message.text}
        </Notice>
      )}

      {pasting && <PasteList onImport={(text) => void importText(text)} onCancel={() => setPasting(false)} />}

      {imported.length > 0 && (
        <div className="flex flex-wrap items-center gap-2 rounded-md border border-olive/50 bg-olive/5 px-3 py-1.5 text-sm" role="group" aria-label="Just added">
          <span className="text-parchment">
            {imported.length} new business{imported.length === 1 ? "" : "es"} added. Add colours, personality or facts on each one first if you know them.
          </span>
          <button
            type="button"
            className="btn-primary ml-auto btn-small"
            onClick={() => {
              void assign("build_site", imported);
              setImported([]);
            }}
          >
            Build sites for these {imported.length}
          </button>
          <button type="button" className="btn-ghost btn-small" onClick={() => setImported([])}>
            Not now
          </button>
        </div>
      )}

      {chosen.size > 0 && (
        <div className="flex flex-wrap items-center gap-2 rounded-md border border-line-strong bg-ash px-3 py-1.5 text-sm" role="toolbar" aria-label="Selected prospects">
          <span className="text-parchment">{chosen.size} selected</span>
          <button type="button" className="btn-primary ml-auto btn-small" onClick={() => void assign("build_site", [...chosen])}>
            Build sites
          </button>
          <button type="button" className="btn-ghost btn-small" onClick={() => void assign("draft_email", [...chosen])}>
            Draft outreach
          </button>
          <button type="button" className="btn-ghost btn-small" onClick={() => setChosen(new Set())}>
            Clear
          </button>
        </div>
      )}

      {adding && (
        <AddProspect
          onDone={(created) => {
            setAdding(false);
            if (created) onSelect(created.id);
          }}
        />
      )}

      {prospects === null ? (
        <Loading rows={4} />
      ) : prospects.length === 0 ? (
        query || stage || due || noWebsite ? (
          <p className="py-6 text-[13px] text-muted">No prospect matches these filters.</p>
        ) : (
          <EmptyState title="No prospects yet">Add one, paste a list, import a CSV, or ask in a chat.</EmptyState>
        )
      ) : (
        <table className="w-full text-left text-sm">
          <thead className="text-xs text-muted">
            <tr className="border-b border-line">
              <th className="w-6 py-1 font-normal">
                <input
                  type="checkbox"
                  aria-label="Select all"
                  checked={prospects.length > 0 && chosen.size === prospects.length}
                  onChange={(e) => setChosen(e.target.checked ? new Set(prospects.map((p) => p.id)) : new Set())}
                />
              </th>
              <th className="py-1 font-normal">Business</th>
              <th className="py-1 font-normal">Stage</th>
              <th className="py-1 font-normal max-sm:hidden">Next</th>
              <th className="py-1 font-normal">Follow up</th>
              <th className="py-1 font-normal">
                <span className="sr-only">Actions</span>
              </th>
            </tr>
          </thead>
          <tbody>
            {prospects.map((p) => (
              <tr key={p.id} className="cursor-pointer border-b border-line/50 hover:bg-charcoal" onClick={() => onSelect(p.id)}>
                <td className="py-1.5 pr-1" onClick={(e) => e.stopPropagation()}>
                  <input
                    type="checkbox"
                    aria-label={`Select ${p.name}`}
                    checked={chosen.has(p.id)}
                    onChange={(e) => {
                      const next = new Set(chosen);
                      if (e.target.checked) next.add(p.id);
                      else next.delete(p.id);
                      setChosen(next);
                    }}
                  />
                </td>
                <td className="py-1.5 pr-2">
                  <button type="button" className="text-left text-ivory" onClick={() => onSelect(p.id)}>
                    {p.name}
                  </button>
                  <div className="text-xs text-muted">
                    {[p.category, p.location].filter(Boolean).join(", ")}{(p.category || p.location) && !p.has_website ? "." : ""}
                    {!p.has_website && <span className="ml-1 text-parchment">No website</span>}
                  </div>
                </td>
                <td className="py-1.5 pr-2 text-parchment">{STAGE_LABEL[p.stage]}</td>
                <td className="py-1.5 pr-2 text-xs text-muted max-sm:hidden">{p.next_action}</td>
                <td className={`py-1.5 text-xs ${p.due ? "text-amber" : "text-muted"}`}>{p.follow_up_on ?? ""}</td>
                <td className="py-1.5 text-right" onClick={(e) => e.stopPropagation()}>
                  {p.stage === "site_built" ? (
                    <button type="button" className="btn-ghost btn-small" onClick={() => onOpenSite(p.id)}>
                      See website
                    </button>
                  ) : (
                    !p.has_website && (
                      <button type="button" className="btn-ghost btn-small" onClick={() => void assign("build_site", [p.id])}>
                        Build site
                      </button>
                    )
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </div>
  );
}

function PasteList({ onImport, onCancel }: { onImport: (text: string) => void; onCancel: () => void }) {
  const [text, setText] = useState("");
  return (
    <form
      className="space-y-2 rounded-md border border-line-strong bg-ash p-3"
      aria-label="Paste a list"
      onSubmit={(e) => {
        e.preventDefault();
        if (text.trim()) onImport(text);
      }}
    >
      <label className="label" htmlFor="paste-list">
        Paste a list of businesses
      </label>
      <textarea
        id="paste-list"
        className="field min-h-40 py-1.5 font-mono text-xs"
        placeholder={"A table from ChatGPT or a website, or rows copied from a spreadsheet, with a header row, e.g.\n| Company | Area | Phone |\n|---|---|---|\n| Southern Air | Loxahatchee | 561-743-3480 |"}
        value={text}
        onChange={(e) => setText(e.target.value)}
      />
      <p className="text-xs text-muted">
        Recognised columns: name/company/business, category/type, area/city/address, phone, email, website, colours, personality, facts. Links are kept in each
        business's notes as its source; they are never opened.
      </p>
      <div className="flex justify-end gap-2">
        <button type="button" className="btn-ghost" onClick={onCancel}>
          Cancel
        </button>
        <button type="submit" className="btn-primary" disabled={!text.trim()}>
          Add businesses
        </button>
      </div>
    </form>
  );
}

function AddProspect({ onDone }: { onDone: (created: Prospect | null) => void }) {
  const [values, setValues] = useState({ name: "", category: "", location: "", website: "" });
  const [error, setError] = useState<string | null>(null);

  async function submit(event: FormEvent) {
    event.preventDefault();
    try {
      onDone(await api.addProspect(values));
    } catch (e) {
      setError(errorText(e));
    }
  }

  return (
    <form onSubmit={submit} className="grid gap-2 rounded-md border border-line-strong bg-ash p-3 sm:grid-cols-2" aria-label="New prospect">
      {(["name", "category", "location", "website"] as const).map((field) => (
        <input
          key={field}
          className="field"
          placeholder={{ name: "Business name", category: "Category (e.g. bakery)", location: "Town or address", website: "Website (leave empty if none)" }[field]}
          aria-label={field}
          value={values[field]}
          required={field === "name"}
          onChange={(e) => setValues({ ...values, [field]: e.target.value })}
        />
      ))}
      {error && <p className="text-sm text-terracotta sm:col-span-2">{error}</p>}
      <div className="flex justify-end gap-2 sm:col-span-2">
        <button type="button" className="btn-ghost" onClick={() => onDone(null)}>
          Cancel
        </button>
        <button type="submit" className="btn-primary" disabled={!values.name.trim()}>
          Add
        </button>
      </div>
    </form>
  );
}

const EDITABLE: { key: keyof Prospect; label: string; wide?: boolean }[] = [
  { key: "name", label: "Business" },
  { key: "category", label: "Category" },
  { key: "location", label: "Location" },
  { key: "contact", label: "Contact person" },
  { key: "email", label: "Email" },
  { key: "phone", label: "Phone" },
  { key: "website", label: "Website" },
  { key: "next_action", label: "Next action", wide: true },
  { key: "brand_colors", label: "Colours (for their website)", wide: true },
  { key: "personality", label: "Personality (how their website should sound)", wide: true },
];

function ProspectDetail({ id, onBack }: { id: number; onBack: () => void }) {
  const [prospect, setProspect] = useState<Prospect | null>(null);
  const [draft, setDraft] = useState<Partial<Prospect>>({});
  const [note, setNote] = useState("");
  const [confirmDelete, setConfirmDelete] = useState(false);
  const [message, setMessage] = useState<{ text: string; error: boolean } | null>(null);

  useEffect(() => {
    void api
      .prospect(id)
      .then((p) => {
        setProspect(p);
        setDraft(p);
      })
      .catch((e) => setMessage({ text: errorText(e), error: true }));
  }, [id]);

  if (!prospect) return message ? <Notice tone="error">{message.text}</Notice> : <Loading rows={4} />;

  async function assign(department: "web_studio" | "outreach", kind: string) {
    try {
      await api.assignWork(department, kind, [id]);
      setMessage({ text: `${department === "web_studio" ? "Web Studio" : "Outreach"} has it. Follow the work on the Floor.`, error: false });
    } catch (e) {
      setMessage({ text: errorText(e), error: true });
    }
  }

  const changes = Object.fromEntries(
    Object.entries(draft).filter(([key, value]) => key !== "events" && value !== (prospect as unknown as Record<string, unknown>)[key]),
  ) as Partial<Prospect>;

  async function save(extra: { note?: string } = {}) {
    try {
      const saved = await api.updateProspect(id, { ...changes, follow_up_on: changes.follow_up_on === undefined ? undefined : changes.follow_up_on || "", ...extra });
      setProspect(saved);
      setDraft(saved);
      setNote("");
      setMessage({ text: "Saved.", error: false });
    } catch (e) {
      setMessage({ text: errorText(e), error: true });
    }
  }

  return (
    <div className="space-y-4">
      <button type="button" className="link text-xs" onClick={onBack}>
        All prospects
      </button>
      <div className="grid gap-3 sm:grid-cols-2">
        {EDITABLE.map(({ key, label, wide }) => (
          <div key={key} className={wide ? "sm:col-span-2" : ""}>
            <label className="label" htmlFor={`p-${key}`}>
              {label}
            </label>
            <input id={`p-${key}`} className="field" value={(draft[key] as string) ?? ""} onChange={(e) => setDraft({ ...draft, [key]: e.target.value })} />
          </div>
        ))}
        <div>
          <label className="label" htmlFor="p-stage">
            Stage
          </label>
          <select id="p-stage" className="field" value={draft.stage} onChange={(e) => setDraft({ ...draft, stage: e.target.value as ProspectStage })}>
            {STAGES.map((s) => (
              <option key={s.key} value={s.key}>
                {s.label}
              </option>
            ))}
          </select>
        </div>
        <div>
          <label className="label" htmlFor="p-follow">
            Follow up on
          </label>
          <input id="p-follow" type="date" className="field" value={draft.follow_up_on ?? ""} onChange={(e) => setDraft({ ...draft, follow_up_on: e.target.value || null })} />
        </div>
        <div className="sm:col-span-2">
          <label className="label" htmlFor="p-facts">
            Facts their website may state
          </label>
          <textarea
            id="p-facts"
            className="field min-h-16"
            placeholder="Only what you know is true, one per line, e.g. Serving Jupiter since 1990"
            value={draft.facts ?? ""}
            onChange={(e) => setDraft({ ...draft, facts: e.target.value })}
          />
        </div>
        <div className="sm:col-span-2">
          <label className="label" htmlFor="p-notes">
            Notes
          </label>
          <textarea id="p-notes" className="field min-h-16" value={draft.notes ?? ""} onChange={(e) => setDraft({ ...draft, notes: e.target.value })} />
        </div>
      </div>
      <div className="flex flex-wrap items-center justify-end gap-2">
        {message && <span className={`mr-auto text-sm ${message.error ? "text-terracotta" : "text-olive"}`}>{message.text}</span>}
        {confirmDelete ? (
          <>
            <span className="text-xs text-terracotta">Delete {prospect.name} and its history permanently?</span>
            <button type="button" className="btn-ghost" onClick={() => setConfirmDelete(false)}>
              Keep
            </button>
            <button
              type="button"
              className="btn-danger"
              onClick={() =>
                void api
                  .deleteProspect(id)
                  .then(onBack)
                  .catch((e) => setMessage({ text: errorText(e), error: true }))
              }
            >
              Delete permanently
            </button>
          </>
        ) : (
          <button type="button" className="btn-ghost" onClick={() => setConfirmDelete(true)}>
            Delete
          </button>
        )}
        <button type="button" className="btn-primary" disabled={Object.keys(changes).length === 0} onClick={() => void save()}>
          Save changes
        </button>
      </div>
      <div className="flex flex-wrap items-center gap-2 border-t border-line pt-3">
        <span className="text-xs text-muted">Departments:</span>
        <button type="button" className="btn-ghost btn-small" onClick={() => void assign("web_studio", "build_site")}>
          Build site
        </button>
        <button type="button" className="btn-ghost btn-small" onClick={() => void assign("outreach", "draft_email")}>
          Draft outreach
        </button>
      </div>

      <section aria-label="History">
        <h3 className="mb-2 section-title">History</h3>
        <form
          className="mb-2 flex gap-2"
          onSubmit={(e) => {
            e.preventDefault();
            if (note.trim()) void save({ note: note.trim() });
          }}
        >
          <input className="field" placeholder="Add a note (a call, a reply, an idea)…" value={note} onChange={(e) => setNote(e.target.value)} aria-label="New note" />
          <button type="submit" className="btn-ghost" disabled={!note.trim()}>
            Add note
          </button>
        </form>
        <ol className="space-y-1">
          {(prospect.events ?? []).map((event) => (
            <li key={event.id} className="text-xs">
              <span className="text-muted">{relativeTime(event.created_at)}, {event.origin === "agent" ? "The Logos" : "you"}: </span>
              <span className="text-parchment">{event.text}</span>
            </li>
          ))}
        </ol>
      </section>
    </div>
  );
}
