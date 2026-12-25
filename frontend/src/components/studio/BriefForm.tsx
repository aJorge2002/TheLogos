import { useState, type FormEvent } from "react";
import { api } from "../../api/client";
import type { SiteBrief, WorkOrder } from "../../api/types";
import { errorText, formatDuration } from "../../lib/format";
import { Notice } from "../ui";

type Detail = Exclude<keyof SiteBrief, "name">;
const DETAILS: { key: Detail; label: string; placeholder: string }[] = [
  { key: "category", label: "Trade", placeholder: "Worked out from the name if empty" },
  { key: "location", label: "Town", placeholder: "Several: Milbrook / Harrow Vale" },
  { key: "phone", label: "Phone", placeholder: "Becomes the main button" },
  { key: "email", label: "Email", placeholder: "" },
  { key: "brand_colors", label: "Colours", placeholder: "Deep green, or #1f6f43" },
  { key: "personality", label: "Voice", placeholder: "Calm and plain-spoken" },
];

/** The instruction for a new website. Only the name is needed; everything else makes it truer. */
export function BriefForm({ typicalSeconds, onBuilt }: { typicalSeconds: number | null; onBuilt: (orders: WorkOrder[]) => void }) {
  const [names, setNames] = useState("");
  const [details, setDetails] = useState<Partial<Record<Detail, string>>>({});
  const [state, setState] = useState<{ sending: boolean; error: string | null }>({ sending: false, error: null });
  const list = names
    .split("\n")
    .map((n) => n.trim())
    .filter(Boolean);
  const several = list.length > 1;

  async function submit(event: FormEvent) {
    event.preventDefault();
    if (list.length === 0 || state.sending) return;
    setState({ sending: true, error: null });
    const given = Object.fromEntries(Object.entries(details).filter(([, v]) => v?.trim()));
    try {
      const orders: WorkOrder[] = [];
      for (const name of list) orders.push(await api.buildSite(several ? { name } : { name, ...given }));
      setNames("");
      setDetails({});
      setState({ sending: false, error: null });
      onBuilt(orders);
    } catch (e) {
      setState({ sending: false, error: errorText(e) });
    }
  }

  const set = (key: Detail) => (value: string) => setDetails((d) => ({ ...d, [key]: value }));
  return (
    <form onSubmit={submit} aria-label="Build a website" className="max-w-2xl space-y-5">
      <div>
        <h2 className="text-lg font-semibold text-ivory">New website</h2>
        <p className="mt-1 text-[13px] leading-relaxed text-muted">
          Give a business name. Web Studio writes the copy, makes the photos, builds a one-page site and checks it, all on this computer.
          {typicalSeconds !== null && ` Recent builds took about ${typicalSeconds >= 90 ? `${Math.round(typicalSeconds / 60)} minutes` : formatDuration(typicalSeconds)}.`}
        </p>
      </div>
      <div>
        <label className="label" htmlFor="ws-name">
          Business name
        </label>
        <textarea
          id="ws-name"
          rows={Math.min(6, Math.max(1, names.split("\n").length))}
          className="field resize-none text-[15px]"
          value={names}
          onChange={(e) => setNames(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === "Enter" && !e.shiftKey) {
              e.preventDefault();
              e.currentTarget.form?.requestSubmit();
            }
          }}
        />
        <p className="mt-1 text-xs text-muted">Shift+Enter adds another business; they are built one after the other.</p>
      </div>
      {!several && (
        <fieldset className="space-y-3">
          <legend className="section-title mb-2">
            What you know <span className="font-normal text-muted">(optional)</span>
          </legend>
          <div className="grid gap-3 sm:grid-cols-2">
            {DETAILS.map(({ key, label, placeholder }) => (
              <div key={key}>
                <label className="label" htmlFor={`ws-${key}`}>
                  {label}
                </label>
                <input id={`ws-${key}`} className="field" placeholder={placeholder} value={details[key] ?? ""} onChange={(e) => set(key)(e.target.value)} />
              </div>
            ))}
          </div>
          <div>
            <label className="label" htmlFor="ws-facts">
              Facts the page may state
            </label>
            <textarea id="ws-facts" rows={3} className="field resize-y" placeholder="One per line, only what is true" value={details.facts ?? ""} onChange={(e) => set("facts")(e.target.value)} />
            <p className="mt-1 text-xs text-muted">The copy may not claim anything else: years, awards, prices and guarantees are refused unless they are here.</p>
          </div>
        </fieldset>
      )}
      {state.error && <Notice tone="error">{state.error}</Notice>}
      <button type="submit" className="btn-primary" disabled={list.length === 0 || state.sending}>
        {several ? `Build ${list.length} websites` : "Build website"}
      </button>
    </form>
  );
}
