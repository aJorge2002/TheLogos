import { useCallback, useEffect, useState, type FormEvent } from "react";
import { api } from "../api/client";
import type { KnowledgeStatus, Memory, Passage, Vault } from "../api/types";
import { relativeTime } from "../lib/format";

const errorText = (e: unknown) => (e instanceof Error ? e.message : String(e));

/** Settings → Knowledge: what The Logos knows (Library, Obsidian), and what it remembers. */
export function KnowledgePanel() {
  const [status, setStatus] = useState<KnowledgeStatus | null>(null);
  const [detected, setDetected] = useState<{ name: string; path: string }[]>([]);
  const [memories, setMemories] = useState<Memory[]>([]);
  const [message, setMessage] = useState<{ text: string; error: boolean } | null>(null);
  const [busy, setBusy] = useState(false);

  const refresh = useCallback(async () => {
    try {
      const [s, d, m] = await Promise.all([api.knowledge(), api.detectedVaults(), api.memories()]);
      setStatus(s);
      setDetected(d);
      setMemories(m);
    } catch (e) {
      setMessage({ text: errorText(e), error: true });
    }
  }, []);

  useEffect(() => {
    void refresh();
  }, [refresh]);

  async function save(vaults: Vault[], auto: boolean) {
    setBusy(true);
    try {
      await api.saveKnowledgeSettings({ vaults, auto });
      setMessage({ text: "Saved. New notes are being indexed.", error: false });
      await refresh();
    } catch (e) {
      setMessage({ text: errorText(e), error: true });
    } finally {
      setBusy(false);
    }
  }

  async function syncNow() {
    setBusy(true);
    try {
      const result = await api.syncKnowledge();
      setMessage(
        result?.error
          ? { text: `Indexing failed: ${result.error}`, error: true }
          : { text: `Up to date: ${result?.added ?? 0} added, ${result?.updated ?? 0} updated, ${result?.removed ?? 0} removed.`, error: false },
      );
      await refresh();
    } catch (e) {
      setMessage({ text: errorText(e), error: true });
    } finally {
      setBusy(false);
    }
  }

  if (!status) return <p className="px-5 py-6 text-sm text-muted">{message?.text ?? "Loading…"}</p>;

  const connected = new Set(status.vaults.map((v) => v.path.toLowerCase()));
  const unconnected = detected.filter((d) => !connected.has(d.path.toLowerCase()));
  const last = status.last_sync;

  return (
    <div className="space-y-7 px-5 py-5">
      <section aria-label="Index">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <p className="text-sm text-parchment">
            <strong className="text-ivory">{status.passages.toLocaleString()}</strong> passages from {status.library_documents} Library
            document{status.library_documents === 1 ? "" : "s"} and {status.vault_notes} note{status.vault_notes === 1 ? "" : "s"}
          </p>
          <button type="button" className="btn-ghost py-1" disabled={busy || status.syncing} onClick={() => void syncNow()}>
            {status.syncing ? "Indexing…" : "Sync now"}
          </button>
        </div>
        <p className="mt-1 text-xs text-muted">
          Search by meaning with <span className="font-mono">{status.model}</span> (local), plus exact words.
          {last && ` Last sync ${relativeTime(new Date(last.at * 1000).toISOString())}.`}
          {last?.error && <span className="text-terracotta"> {last.error}</span>}
        </p>
        <label className="mt-3 flex items-center gap-2 text-sm text-parchment">
          <input type="checkbox" checked={status.auto} disabled={busy} onChange={(e) => void save(status.vaults, e.target.checked)} />
          Add clearly related passages to chats automatically (replies cite them as [1], [2]…)
        </label>
      </section>

      <section aria-label="Obsidian vaults">
        <h3 className="smallcaps mb-2 text-sm text-bronze">Obsidian</h3>
        {status.vaults.length === 0 && <p className="text-xs text-muted">No vault connected.</p>}
        <ul className="space-y-2">
          {status.vaults.map((vault) => (
            <li key={vault.path} className="rounded-md border border-line px-3 py-2">
              <div className="flex items-center justify-between gap-3">
                <div className="min-w-0">
                  <p className="text-sm text-ivory">{vault.name}</p>
                  <p className="truncate font-mono text-xs text-muted">{vault.path}</p>
                </div>
                <button
                  type="button"
                  className="btn-ghost py-1 text-xs"
                  disabled={busy}
                  onClick={() => void save(status.vaults.filter((v) => v.path !== vault.path), status.auto)}
                >
                  Disconnect
                </button>
              </div>
              <label className="mt-2 flex items-center gap-2 text-xs text-parchment">
                <input
                  type="checkbox"
                  checked={vault.write}
                  disabled={busy}
                  onChange={(e) =>
                    void save(status.vaults.map((v) => (v.path === vault.path ? { ...v, write: e.target.checked } : v)), status.auto)
                  }
                />
                May write notes in <span className="font-mono">{vault.name}\Logos\</span> — every write asks you first
              </label>
            </li>
          ))}
        </ul>
        {unconnected.length > 0 && (
          <div className="mt-3">
            <p className="mb-1 text-xs text-muted">Found on this computer:</p>
            <div className="flex flex-wrap gap-2">
              {unconnected.map((d) => (
                <button
                  key={d.path}
                  type="button"
                  className="btn-ghost py-1 text-xs"
                  disabled={busy}
                  title={d.path}
                  onClick={() => void save([...status.vaults, { name: d.name, path: d.path, write: false }], status.auto)}
                >
                  Connect {d.name}
                </button>
              ))}
            </div>
          </div>
        )}
      </section>

      <Memories memories={memories} onChange={refresh} onError={(text) => setMessage({ text, error: true })} />

      <SearchTest />

      {message && (
        <p role="status" className={`text-sm ${message.error ? "text-terracotta" : "text-olive"}`}>
          {message.text}
        </p>
      )}
    </div>
  );
}

function Memories({ memories, onChange, onError }: { memories: Memory[]; onChange: () => Promise<void>; onError: (text: string) => void }) {
  const [draft, setDraft] = useState("");
  const [editing, setEditing] = useState<{ id: number; text: string } | null>(null);

  async function run(action: () => Promise<unknown>) {
    try {
      await action();
      await onChange();
    } catch (e) {
      onError(errorText(e));
    }
  }

  async function add(event: FormEvent) {
    event.preventDefault();
    if (!draft.trim()) return;
    await run(() => api.addMemory(draft.trim()));
    setDraft("");
  }

  return (
    <section aria-label="Memories">
      <h3 className="smallcaps mb-1 text-sm text-bronze">Memories</h3>
      <p className="mb-2 text-xs text-muted">Facts The Logos keeps in mind in every chat. It may suggest new ones; each needs your approval.</p>
      <ul className="space-y-1">
        {memories.map((memory) =>
          editing?.id === memory.id ? (
            <li key={memory.id}>
              <form
                className="flex gap-2"
                onSubmit={(e) => {
                  e.preventDefault();
                  void run(() => api.updateMemory(memory.id, editing.text)).then(() => setEditing(null));
                }}
              >
                <input className="field py-1 text-sm" value={editing.text} maxLength={500} autoFocus onChange={(e) => setEditing({ id: memory.id, text: e.target.value })} aria-label="Memory" />
                <button type="submit" className="btn-ghost py-1 text-xs">
                  Save
                </button>
              </form>
            </li>
          ) : (
            <li key={memory.id} className="group flex items-start justify-between gap-2 rounded px-2 py-1 hover:bg-charcoal/60">
              <span className="text-sm text-parchment">
                {memory.text}
                {memory.origin === "model" && <span className="ml-1 text-xs text-muted">(suggested in a chat)</span>}
              </span>
              <span className="flex shrink-0 gap-1 opacity-0 group-hover:opacity-100 max-md:opacity-100">
                <button type="button" className="text-xs text-muted hover:text-ivory" onClick={() => setEditing({ id: memory.id, text: memory.text })}>
                  Edit
                </button>
                <button type="button" className="text-xs text-muted hover:text-terracotta" aria-label={`Forget: ${memory.text}`} onClick={() => void run(() => api.deleteMemory(memory.id))}>
                  Forget
                </button>
              </span>
            </li>
          ),
        )}
      </ul>
      <form className="mt-2 flex gap-2" onSubmit={add}>
        <input className="field py-1 text-sm" placeholder="e.g. My business is called Solwise" value={draft} maxLength={500} onChange={(e) => setDraft(e.target.value)} aria-label="New memory" />
        <button type="submit" className="btn-ghost py-1 text-xs" disabled={!draft.trim()}>
          Remember
        </button>
      </form>
    </section>
  );
}

function SearchTest() {
  const [query, setQuery] = useState("");
  const [results, setResults] = useState<Passage[] | null>(null);
  const [error, setError] = useState<string | null>(null);

  async function search(event: FormEvent) {
    event.preventDefault();
    if (!query.trim()) return;
    try {
      setResults(await api.searchKnowledge(query.trim()));
      setError(null);
    } catch (e) {
      setError(errorText(e));
    }
  }

  return (
    <section aria-label="Try a search">
      <h3 className="smallcaps mb-2 text-sm text-bronze">Try a search</h3>
      <form className="flex gap-2" onSubmit={search}>
        <input className="field py-1 text-sm" placeholder="What do my notes say about…" value={query} onChange={(e) => setQuery(e.target.value)} aria-label="Search knowledge" />
        <button type="submit" className="btn-ghost py-1 text-xs" disabled={!query.trim()}>
          Search
        </button>
      </form>
      {error && <p className="mt-2 text-sm text-terracotta">{error}</p>}
      {results && results.length === 0 && <p className="mt-2 text-xs text-muted">Nothing found.</p>}
      {results && results.length > 0 && (
        <ol className="mt-2 space-y-2">
          {results.map((r) => (
            <li key={r.chunk_id} className="rounded-md border border-line px-3 py-2">
              <p className="text-xs text-muted">
                <a href={r.url} target={r.kind === "library" ? "_blank" : undefined} rel="noopener noreferrer" className="text-parchment underline decoration-line underline-offset-2">
                  {r.title}
                </a>
                {r.heading && ` › ${r.heading}`} · {r.kind === "vault" ? "Obsidian" : "Library"}
                {r.similarity !== null && ` · match ${Math.round(r.similarity * 100)}%`}
              </p>
              <p className="mt-1 line-clamp-3 text-sm text-parchment">{r.text}</p>
            </li>
          ))}
        </ol>
      )}
    </section>
  );
}
