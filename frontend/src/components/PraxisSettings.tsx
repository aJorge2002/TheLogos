import { useCallback, useEffect, useState, type FormEvent } from "react";
import { api } from "../api/client";
import type { AuditEntry, Permissions, ToolInfo, ToolMode } from "../api/types";
import { relativeTime } from "../lib/format";
import { ConfirmDialog } from "./Dialog";
import { CloseIcon, RefreshIcon } from "./icons";

const errorText = (e: unknown) => (e instanceof Error ? e.message : String(e));

const MODE_LABEL: Record<ToolMode, string> = { allow: "Allow", ask: "Ask first", deny: "Never" };
const RISK_DEFAULT: Record<string, ToolMode> = { read: "allow", write: "ask", execute: "ask", network: "ask" };

/** Settings → Permissions: whether tools are on, which folders, and each tool's mode. */
export function PermissionsPanel() {
  const [permissions, setPermissions] = useState<Permissions | null>(null);
  const [tools, setTools] = useState<ToolInfo[]>([]);
  const [folder, setFolder] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);
  const [confirmAllow, setConfirmAllow] = useState<ToolInfo | null>(null);

  const load = useCallback(async () => {
    try {
      const [p, t] = await Promise.all([api.permissions(), api.tools()]);
      setPermissions(p);
      setTools(t);
      setError(null);
    } catch (e) {
      setError(errorText(e));
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  async function save(changes: Parameters<typeof api.updatePermissions>[0]) {
    setSaving(true);
    try {
      setPermissions(await api.updatePermissions(changes));
      setTools(await api.tools());
      setError(null);
      return true;
    } catch (e) {
      setError(errorText(e));
      return false;
    } finally {
      setSaving(false);
    }
  }

  async function addFolder(event: FormEvent) {
    event.preventDefault();
    if (!permissions || !folder.trim()) return;
    if (await save({ roots: [...permissions.roots, folder.trim()] })) setFolder("");
  }

  if (!permissions) {
    return <p className="px-5 py-6 text-sm text-muted">{error ?? "Loading…"}</p>;
  }

  return (
    <div className="space-y-6 px-5 py-5">
      <label className="flex items-start gap-3">
        <input
          type="checkbox"
          className="mt-1 accent-[#B49B6A]"
          checked={permissions.tools_enabled}
          disabled={saving}
          onChange={(e) => void save({ tools_enabled: e.target.checked })}
        />
        <span>
          <span className="block text-sm text-ivory">Let The Logos use tools</span>
          <span className="block text-xs text-muted">
            Every tool use follows your rules below and is recorded under Activity.
          </span>
        </span>
      </label>

      <section className="space-y-2">
        <h3 className="smallcaps text-sm text-bronze">Allowed folders</h3>
        <p className="text-xs text-muted">
          File tools can only see inside these folders. Secrets (.env, keys), version control and databases stay
          hidden even here.
        </p>
        {permissions.roots.length === 0 ? (
          <p className="rounded-md border border-dashed border-line px-3 py-2 text-sm text-muted">
            No folders yet — file tools are switched off until you add one.
          </p>
        ) : (
          <ul className="space-y-1">
            {permissions.roots.map((root) => (
              <li key={root} className="flex items-center gap-2 rounded-md border border-line bg-obsidian/60 px-3 py-1.5">
                <span className="min-w-0 flex-1 font-mono text-xs break-all text-parchment">{root}</span>
                <button
                  type="button"
                  className="icon-btn h-7 w-7 hover:text-terracotta"
                  aria-label={`Remove ${root}`}
                  disabled={saving}
                  onClick={() => void save({ roots: permissions.roots.filter((r) => r !== root) })}
                >
                  <CloseIcon size={14} />
                </button>
              </li>
            ))}
          </ul>
        )}
        <form onSubmit={addFolder} className="flex gap-2">
          <input
            className="field font-mono text-xs"
            placeholder="C:\Users\you\Documents\Notes"
            value={folder}
            onChange={(e) => setFolder(e.target.value)}
            aria-label="Folder to allow"
          />
          <button type="submit" className="btn-ghost shrink-0" disabled={saving || !folder.trim()}>
            Allow folder
          </button>
        </form>
      </section>

      <section className="space-y-2">
        <h3 className="smallcaps text-sm text-bronze">Tools</h3>
        <ul className="divide-y divide-line/60 rounded-md border border-line">
          {tools.map((tool) => {
            const overridden = tool.name in permissions.tool_modes;
            return (
              <li key={tool.name} className="flex flex-wrap items-center gap-x-3 gap-y-1 px-3 py-2">
                <div className="min-w-0 flex-1">
                  <div className="flex items-center gap-2 text-sm">
                    <span className="font-mono text-ivory">{tool.name}</span>
                    <span className="text-xs text-muted">{tool.risk}</span>
                    {!tool.offered && permissions.tools_enabled && tool.needs_folders && permissions.roots.length === 0 && (
                      <span className="text-xs text-muted italic">needs a folder</span>
                    )}
                  </div>
                  <p className="text-xs text-muted">{tool.description}</p>
                </div>
                <select
                  className="rounded-md border border-line bg-ash px-2 py-1 text-xs text-parchment focus:border-bronze focus:outline-none"
                  value={overridden ? tool.mode : "default"}
                  disabled={saving}
                  aria-label={`Permission for ${tool.name}`}
                  onChange={(e) => {
                    const value = e.target.value;
                    if (value === "allow" && tool.risk !== "read") {
                      setConfirmAllow(tool); // a deliberate choice: confirm first
                      return;
                    }
                    void save({ tool_modes: { [tool.name]: value === "default" ? null : (value as ToolMode) } });
                  }}
                >
                  <option value="default">Default ({MODE_LABEL[RISK_DEFAULT[tool.risk] ?? "ask"]})</option>
                  <option value="allow">Allow</option>
                  <option value="ask">Ask first</option>
                  <option value="deny">Never</option>
                </select>
              </li>
            );
          })}
        </ul>
        <div className="space-y-1 rounded-md border border-line bg-obsidian/60 px-3 py-2 text-xs text-muted">
          <p className="text-parchment">Safeguards — these always ask, even for tools set to Allow:</p>
          <ul className="list-disc space-y-0.5 pl-4">
            <li>Deleting, moving or overwriting files; disks, the registry, shutting down, stopping programs.</li>
            <li>Network access, starting other programs or shells, and hidden or generated code.</li>
            <li>Anything beyond reading after the model has read a file — its contents could be steering it.</li>
          </ul>
          <p>Safeguards catch the usual ways of doing these things; they are a tripwire, not a sandbox.</p>
        </div>
        {permissions.workspace && (
          <p className="text-xs text-muted">
            Python and commands run in <span className="font-mono break-all text-parchment">{permissions.workspace}</span>,
            stop after 60 seconds, and cannot see your API keys.
          </p>
        )}
      </section>

      {confirmAllow && (
        <ConfirmDialog
          title={`Allow ${confirmAllow.name} without asking?`}
          message={
            confirmAllow.risk === "execute" ? (
              <>
                <code className="font-mono">{confirmAllow.name}</code> will run code the model writes on this computer,
                with your permissions, without showing it to you first. There is no sandbox. The safeguards still stop
                deleting, overwriting, network access and other risky actions for your approval — but they recognise
                the usual ways of doing those things, not every way. Every run is recorded under Activity.
              </>
            ) : (
              <>
                <code className="font-mono">{confirmAllow.name}</code> will change files in your allowed folders without
                asking first. Replacing an existing file or creating a script still asks. Every change is recorded
                under Activity.
              </>
            )
          }
          confirmLabel="Allow without asking"
          onCancel={() => setConfirmAllow(null)}
          onConfirm={() => {
            const tool = confirmAllow;
            setConfirmAllow(null);
            void save({ tool_modes: { [tool.name]: "allow" } });
          }}
        />
      )}

      {error && (
        <p role="alert" className="text-sm text-terracotta">
          {error}
        </p>
      )}
    </div>
  );
}

const DECISION_STYLE: Record<AuditEntry["decision"], string> = {
  allowed: "text-olive",
  approved: "text-olive",
  denied: "text-amber",
  blocked: "text-terracotta",
};

function describeDecision(entry: AuditEntry): string {
  const by = {
    policy: "by your rules",
    user: "by you",
    conversation: "for this conversation",
    timeout: "no answer in time",
    cancelled: "stopped",
  }[entry.decided_by];
  return `${entry.decision[0].toUpperCase()}${entry.decision.slice(1)} ${by}`;
}

/** Settings → Activity: the audit log of every tool action, newest first. */
export function ActivityPanel() {
  const [entries, setEntries] = useState<AuditEntry[] | null>(null);
  const [more, setMore] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async (beforeId?: number) => {
    try {
      const page = await api.audit(beforeId);
      setEntries((prev) => (beforeId ? [...(prev ?? []), ...page] : page));
      setMore(page.length === 50);
      setError(null);
    } catch (e) {
      setError(errorText(e));
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  return (
    <div className="space-y-3 px-5 py-5">
      <div className="flex items-center justify-between gap-3">
        <p className="text-xs text-muted">Every tool action and decision. This record cannot be edited or deleted.</p>
        <button type="button" className="btn-ghost shrink-0" onClick={() => void load()}>
          <RefreshIcon size={14} /> Refresh
        </button>
      </div>
      {error && <p className="text-sm text-terracotta">{error}</p>}
      {entries === null ? (
        <p className="text-sm text-muted">Loading…</p>
      ) : entries.length === 0 ? (
        <p className="rounded-md border border-dashed border-line px-3 py-6 text-center text-sm text-muted">
          No tool activity yet.
        </p>
      ) : (
        <ul className="divide-y divide-line/60 rounded-md border border-line" aria-label="Tool activity">
          {entries.map((entry) => (
            <li key={entry.id} className="px-3 py-2 text-sm">
              <div className="flex flex-wrap items-center gap-x-3 gap-y-0.5">
                <span className="font-mono text-ivory">{entry.tool}</span>
                <span className={`text-xs ${DECISION_STYLE[entry.decision]}`}>{describeDecision(entry)}</span>
                {entry.status === "error" && <span className="text-xs text-terracotta">failed</span>}
                <span className="ml-auto text-xs text-muted" title={entry.created_at}>
                  {relativeTime(entry.created_at)}
                </span>
              </div>
              {Object.keys(entry.arguments).length > 0 && (
                <div className="mt-0.5 font-mono text-xs break-all text-parchment/80">
                  {Object.entries(entry.arguments)
                    .map(([k, v]) => `${k}: ${typeof v === "string" ? v : JSON.stringify(v)}`)
                    .join(" · ")}
                </div>
              )}
              {(entry.error || entry.result_size !== null) && (
                <div className="mt-0.5 text-xs text-muted">
                  {entry.error
                    ? entry.error
                    : `${entry.result_size?.toLocaleString()} characters returned${
                        entry.duration_ms !== null ? ` in ${entry.duration_ms} ms` : ""
                      }`}
                </div>
              )}
            </li>
          ))}
        </ul>
      )}
      {more && entries && (
        <div className="flex justify-center">
          <button type="button" className="btn-ghost" onClick={() => void load(entries[entries.length - 1]?.id)}>
            Show older
          </button>
        </div>
      )}
    </div>
  );
}
