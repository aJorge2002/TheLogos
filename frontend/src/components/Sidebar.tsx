import { useState, type FormEvent } from "react";
import type { Conversation } from "../api/types";
import { relativeTime } from "../lib/format";
import { GearIcon, LibraryIcon, LogosMark, MaskIcon, PencilIcon, PlusIcon, TrashIcon } from "./icons";
import type { SettingsTab } from "./SettingsDialog";

export type Health = "ok" | "degraded" | "down" | "unknown";

interface Props {
  conversations: Conversation[];
  listState: "loading" | "ready" | "error";
  activeId: number | null;
  streamingId: number | null;
  health: Health;
  onNew: () => void;
  /** Open the Business window; ``businessDue`` counts follow-ups due. */
  onBusiness: () => void;
  businessDue: number;
  /** Open the Plans window; ``plansAttention`` counts plans waiting for the user. */
  onPlans: () => void;
  plansAttention: number;
  /** Start a chat that keeps nothing. */
  onIncognito: () => void;
  incognito: boolean;
  onOpen: (id: number) => void;
  onRename: (id: number, title: string) => Promise<void>;
  onDelete: (conversation: Conversation) => void;
  onSettings: (tab: SettingsTab) => void;
}

const HEALTH: Record<Health, { dot: string; label: string }> = {
  ok: { dot: "bg-olive", label: "All systems operational" },
  degraded: { dot: "bg-amber", label: "Degraded — provider unreachable" },
  down: { dot: "bg-terracotta", label: "Backend unreachable" },
  unknown: { dot: "bg-muted", label: "Checking status…" },
};

export function Sidebar(props: Props) {
  const { conversations, listState, activeId, streamingId, health } = props;
  const [editing, setEditing] = useState<number | null>(null);
  const [draft, setDraft] = useState("");

  async function submitRename(event: FormEvent, id: number) {
    event.preventDefault();
    const title = draft.trim();
    if (title) await props.onRename(id, title);
    setEditing(null);
  }

  return (
    <aside className="flex h-full w-72 flex-col border-r border-line bg-ash">
      <div className="px-5 pt-5 pb-4">
        <div className="flex items-center gap-3">
          <LogosMark />
          <div>
            <div className="font-serif text-lg tracking-[0.28em] text-ivory">THE LOGOS</div>
            <div className="text-[0.68rem] tracking-[0.22em] text-muted uppercase">Reason · Wisdom · Action</div>
          </div>
        </div>
        <button type="button" onClick={props.onNew} className="btn-ghost mt-5 w-full justify-start">
          <PlusIcon /> New conversation
        </button>
        <button
          type="button"
          onClick={props.onIncognito}
          className={`btn-ghost mt-1.5 w-full justify-start ${props.incognito ? "border-bronze text-ivory" : ""}`}
          aria-pressed={props.incognito}
          title="Nothing is saved: no history, no uploads, no images"
        >
          <MaskIcon /> Incognito chat
        </button>
        <button type="button" onClick={props.onBusiness} className="btn-ghost mt-1.5 w-full justify-start">
          <span aria-hidden="true" className="w-4 text-center font-mono text-xs">◆</span> Business
          {props.businessDue > 0 && (
            <span className="ml-auto rounded-full bg-amber px-1.5 text-xs text-obsidian" aria-label={`${props.businessDue} follow-ups due`}>
              {props.businessDue}
            </span>
          )}
        </button>
        <button type="button" onClick={props.onPlans} className="btn-ghost mt-1.5 w-full justify-start">
          <span aria-hidden="true" className="w-4 text-center font-mono text-xs">☰</span> Plans
          {props.plansAttention > 0 && (
            <span className="ml-auto rounded-full bg-bronze px-1.5 text-xs text-obsidian" aria-label={`${props.plansAttention} need you`}>
              {props.plansAttention}
            </span>
          )}
        </button>
      </div>

      <nav className="flex-1 overflow-y-auto px-2 pb-2" aria-label="Conversation history">
        <div className="smallcaps px-3 pb-2 text-xs text-muted">History</div>
        {listState === "loading" && <p className="px-3 text-sm text-muted">Loading…</p>}
        {listState === "error" && <p className="px-3 text-sm text-terracotta">Could not load conversations.</p>}
        {listState === "ready" && conversations.length === 0 && (
          <p className="px-3 text-sm text-muted">No conversations yet.</p>
        )}
        <ul className="space-y-0.5">
          {conversations.map((c) => (
            <li key={c.id}>
              {editing === c.id ? (
                <form onSubmit={(e) => submitRename(e, c.id)} className="px-1 py-0.5">
                  <input
                    autoFocus
                    value={draft}
                    maxLength={200}
                    onChange={(e) => setDraft(e.target.value)}
                    onBlur={() => setEditing(null)}
                    onKeyDown={(e) => e.key === "Escape" && setEditing(null)}
                    className="field py-1.5"
                    aria-label="Conversation title"
                  />
                </form>
              ) : (
                <div
                  className={`group relative flex items-center rounded-md ${
                    c.id === activeId ? "bg-charcoal" : "hover:bg-charcoal/60"
                  }`}
                >
                  {c.id === activeId && <span className="absolute top-2 bottom-2 left-0 w-0.5 rounded bg-bronze" />}
                  <button
                    type="button"
                    onClick={() => props.onOpen(c.id)}
                    className="min-w-0 flex-1 px-3 py-2 text-left"
                    aria-current={c.id === activeId ? "page" : undefined}
                  >
                    <div className={`truncate text-sm ${c.id === activeId ? "text-ivory" : "text-parchment"}`}>
                      {c.title}
                    </div>
                    <div className="text-[0.7rem] text-muted">
                      {c.id === streamingId ? "Generating…" : relativeTime(c.updated_at)}
                    </div>
                  </button>
                  <div className="flex shrink-0 pr-1 opacity-0 transition-opacity group-focus-within:opacity-100 group-hover:opacity-100 max-md:opacity-100">
                    <button
                      type="button"
                      className="icon-btn h-7 w-7"
                      aria-label={`Rename ${c.title}`}
                      onClick={() => {
                        setDraft(c.title);
                        setEditing(c.id);
                      }}
                    >
                      <PencilIcon size={14} />
                    </button>
                    <button
                      type="button"
                      className="icon-btn h-7 w-7 hover:text-terracotta"
                      aria-label={`Delete ${c.title}`}
                      onClick={() => props.onDelete(c)}
                    >
                      <TrashIcon size={14} />
                    </button>
                  </div>
                </div>
              )}
            </li>
          ))}
        </ul>
      </nav>

      <div className="flex items-center justify-between border-t border-line px-3 py-2.5">
        <button
          type="button"
          onClick={() => props.onSettings("system")}
          className="flex min-w-0 items-center gap-2 rounded-md px-2 py-1 text-xs text-muted hover:text-ivory"
          title={HEALTH[health].label}
        >
          <span className={`h-2 w-2 shrink-0 rounded-full ${HEALTH[health].dot}`} />
          <span className="truncate">{HEALTH[health].label}</span>
        </button>
        <div className="flex">
          <button
            type="button"
            className="icon-btn"
            onClick={() => props.onSettings("library")}
            aria-label="Library of Alexandria"
            title="Library of Alexandria"
          >
            <LibraryIcon size={18} />
          </button>
          <button type="button" className="icon-btn" onClick={() => props.onSettings("preferences")} aria-label="Settings">
            <GearIcon size={18} />
          </button>
        </div>
      </div>
    </aside>
  );
}
