import { useMemo, useState, type FormEvent, type ReactNode } from "react";
import type { Conversation, Runtime } from "../api/types";
import { dayGroup } from "../lib/format";
import type { Route } from "../lib/route";
import { BusinessIcon, ChatIcon, GearIcon, LibraryIcon, LogosMark, MaskIcon, PencilIcon, PlansIcon, PlusIcon, StudioIcon, TrashIcon } from "./icons";
import { RuntimePanel, type Health } from "./RuntimePanel";
import type { SettingsTab } from "./SettingsDialog";
import { Dot } from "./ui";

interface Props {
  page: Route["page"];
  onNavigate: (page: Route["page"]) => void;
  conversations: Conversation[];
  listState: "loading" | "ready" | "error";
  activeId: number | null;
  streamingId: number | null;
  runtime: Runtime | null;
  health: Health;
  generating: string | null;
  asking: boolean;
  onNew: () => void;
  /** Start a chat that keeps nothing. */
  onIncognito: () => void;
  incognito: boolean;
  onOpen: (id: number) => void;
  onRename: (id: number, title: string) => Promise<void>;
  onDelete: (conversation: Conversation) => void;
  onSettings: (tab: SettingsTab) => void;
}

/** A filter earns its place once the list no longer fits at a glance. */
const FILTER_FROM = 10;

export function Sidebar(props: Props) {
  const { page, conversations, listState, activeId, streamingId, runtime } = props;
  const [query, setQuery] = useState("");
  const attention = runtime?.attention;
  const waiting = attention ? attention.follow_ups + attention.drafts + attention.orders : 0;
  const building = runtime?.working.some((w) => w.department === "web_studio") ?? false;

  const groups = useMemo(() => {
    const needle = query.trim().toLowerCase();
    const found = new Map<string, Conversation[]>();
    for (const c of conversations) {
      if (needle && !c.title.toLowerCase().includes(needle)) continue;
      const key = dayGroup(c.updated_at);
      found.set(key, [...(found.get(key) ?? []), c]);
    }
    return [...found.entries()];
  }, [conversations, query]);

  const item = (key: Route["page"], label: string, icon: ReactNode, extra?: ReactNode) => (
    <li>
      <button
        type="button"
        onClick={() => props.onNavigate(key)}
        aria-current={page === key ? "page" : undefined}
        className={`flex h-8 w-full items-center gap-2.5 rounded-md px-2.5 text-[13px] ${page === key ? "bg-charcoal font-medium text-ivory" : "text-parchment hover:bg-charcoal/60 hover:text-ivory"}`}
      >
        {icon}
        {label}
        {extra && <span className="ml-auto flex items-center">{extra}</span>}
      </button>
    </li>
  );
  const count = (n: number, label: string) =>
    n > 0 ? (
      <span className="text-xs text-amber tabular-nums" aria-label={`${n} ${label}`}>
        {n}
      </span>
    ) : undefined;

  return (
    <aside className="flex h-full w-64 flex-col border-r border-line bg-ash">
      <div className="flex h-13 shrink-0 items-center gap-2.5 px-4">
        <LogosMark size={22} />
        <span className="font-serif text-[17px] tracking-wide text-ivory">The Logos</span>
      </div>

      <div className="flex gap-1.5 px-3 pb-3">
        <button type="button" onClick={props.onNew} className="btn-ghost flex-1 justify-start px-2.5">
          <PlusIcon /> New chat
        </button>
        <button
          type="button"
          onClick={props.onIncognito}
          className={`btn-ghost w-8 px-0 ${props.incognito ? "border-parchment text-ivory" : ""}`}
          aria-pressed={props.incognito}
          aria-label="Incognito chat"
          title="Incognito chat: nothing is saved"
        >
          <MaskIcon size={18} />
        </button>
      </div>

      <nav aria-label="Workspaces" className="px-3 pb-4">
        <ul className="space-y-0.5">
          {item("chat", "Chat", <ChatIcon />)}
          {item("studio", "Web Studio", <StudioIcon />, building ? <Dot tone="working" /> : undefined)}
          {item("business", "Business", <BusinessIcon />, count(waiting, "waiting for you"))}
          {item("plans", "Plans", <PlansIcon />, count(attention?.plans ?? 0, "plans need you"))}
          {item("library", "Library", <LibraryIcon />)}
        </ul>
      </nav>

      <nav className="min-h-0 flex-1 overflow-y-auto px-3 pb-3" aria-label="Conversation history">
        {conversations.length >= FILTER_FROM && (
          <input className="field mb-2 min-h-7 py-0.5 text-xs" placeholder="Filter chats" aria-label="Filter chats" value={query} onChange={(e) => setQuery(e.target.value)} />
        )}
        {listState === "error" && <p className="px-2.5 text-xs text-terracotta">Could not load your chats.</p>}
        {listState === "ready" && conversations.length === 0 && <p className="px-2.5 text-xs text-muted">Your chats will be listed here.</p>}
        {query && groups.length === 0 && <p className="px-2.5 text-xs text-muted">No chat has “{query}” in its title.</p>}
        {groups.map(([label, items]) => (
          <section key={label} aria-label={label} className="mb-3">
            <h2 className="px-2.5 pb-1 text-[11px] text-muted">{label}</h2>
            <ul className="space-y-px">
              {items.map((c) => (
                <ConversationRow key={c.id} conversation={c} active={page === "chat" && c.id === activeId} streaming={c.id === streamingId} {...props} />
              ))}
            </ul>
          </section>
        ))}
      </nav>

      <button type="button" className="flex items-center gap-2.5 border-t border-line px-4 py-2.5 text-left text-[13px] text-parchment hover:bg-charcoal hover:text-ivory" onClick={() => props.onSettings("preferences")}>
        <GearIcon /> Settings
      </button>
      <RuntimePanel runtime={runtime} health={props.health} generating={props.generating} asking={props.asking} onSystem={() => props.onSettings("system")} />
    </aside>
  );
}

function ConversationRow({
  conversation: c,
  active,
  streaming,
  onOpen,
  onRename,
  onDelete,
}: { conversation: Conversation; active: boolean; streaming: boolean } & Pick<Props, "onOpen" | "onRename" | "onDelete">) {
  const [draft, setDraft] = useState<string | null>(null);

  async function submit(event: FormEvent) {
    event.preventDefault();
    const title = draft?.trim();
    if (title) await onRename(c.id, title);
    setDraft(null);
  }

  if (draft !== null) {
    return (
      <li>
        <form onSubmit={submit}>
          <input
            autoFocus
            value={draft}
            maxLength={200}
            onChange={(e) => setDraft(e.target.value)}
            onBlur={() => setDraft(null)}
            onKeyDown={(e) => e.key === "Escape" && setDraft(null)}
            className="field"
            aria-label="Conversation title"
          />
        </form>
      </li>
    );
  }
  return (
    <li className={`group flex h-8 items-center rounded-md ${active ? "bg-charcoal" : "hover:bg-charcoal/60"}`}>
      <button
        type="button"
        onClick={() => onOpen(c.id)}
        aria-current={active ? "page" : undefined}
        title={c.title}
        className={`flex h-full min-w-0 flex-1 items-center gap-2 px-2.5 text-left text-[13px] ${active ? "text-ivory" : "text-parchment"}`}
      >
        <span className="truncate">{c.title}</span>
        {streaming && <Dot tone="working" />}
      </button>
      <div className="hidden shrink-0 pr-1 group-focus-within:flex group-hover:flex max-md:flex">
        <button type="button" className="icon-btn h-6 w-6" aria-label={`Rename ${c.title}`} onClick={() => setDraft(c.title)}>
          <PencilIcon size={13} />
        </button>
        <button type="button" className="icon-btn h-6 w-6 hover:text-terracotta" aria-label={`Delete ${c.title}`} onClick={() => onDelete(c)}>
          <TrashIcon size={13} />
        </button>
      </div>
    </li>
  );
}
