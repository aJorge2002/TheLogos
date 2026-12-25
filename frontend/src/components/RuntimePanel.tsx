import { useState } from "react";
import type { Runtime } from "../api/types";
import { formatBytes, formatDuration, formatModelSize, formatTokens } from "../lib/format";
import { ChevronIcon } from "./icons";
import { Dot, type Tone } from "./ui";

export type Health = "ok" | "degraded" | "down" | "unknown";

interface Props {
  runtime: Runtime | null;
  health: Health;
  /** The model answering in a chat right now, if any. */
  generating: string | null;
  /** That reply is waiting for the user to allow a tool. */
  asking?: boolean;
  onSystem: () => void;
}

/** One line: what matters most about the machine at this moment. */
export function runtimeLine({ runtime, health, generating, asking }: Omit<Props, "onSystem">): { tone: Tone; text: string } {
  if (health === "down") return { tone: "error", text: "Server not reachable" };
  if (generating && asking) return { tone: "attention", text: "Waiting for your approval" };
  if (generating) return { tone: "working", text: `${generating} is answering` };
  const work = runtime?.working[0];
  if (work) return { tone: "working", text: `${work.department_label}: ${work.progress || "starting"}` };
  if (health === "degraded") return { tone: "attention", text: "Model provider not reachable" };
  if (health === "unknown") return { tone: "idle", text: "Checking…" };
  if (runtime?.images.generating) return { tone: "working", text: "Making an image" };
  const model = runtime?.models[0];
  return { tone: "ok", text: model ? `${model.name} in memory` : "Ready, no model loaded" };
}

function Fact({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div className="flex justify-between gap-3">
      <dt className="shrink-0 text-muted">{label}</dt>
      <dd className="min-w-0 truncate text-right text-parchment">{children}</dd>
    </div>
  );
}

/** The local machinery, one click away from every workspace: models in memory, where they run, free memory. */
export function RuntimePanel(props: Props) {
  const { runtime, onSystem } = props;
  const [open, setOpen] = useState(false);
  const line = runtimeLine(props);
  const memory = runtime?.memory;
  const used = memory ? memory.total_bytes - memory.available_bytes : 0;
  return (
    <section aria-label="Runtime" className="border-t border-line">
      {open && (
        <div className="space-y-3 border-b border-line px-4 py-3 text-xs">
          {!runtime ? (
            <p className="text-muted">Runtime details are not available.</p>
          ) : (
            <>
              {runtime.models.length === 0 && <p className="text-muted">No model in memory. The next message loads one.</p>}
              {runtime.models.map((m) => {
                const share = m.size_bytes && m.gpu_bytes !== null ? Math.round((m.gpu_bytes / m.size_bytes) * 100) : null;
                const left = m.expires_at ? (new Date(m.expires_at).getTime() - Date.now()) / 1000 : null;
                return (
                  <dl key={`${m.provider}/${m.name}`} className="space-y-1">
                    <Fact label="Model">
                      <span className="text-ivory">{m.name}</span>
                    </Fact>
                    {m.size_bytes !== null && <Fact label="Size in memory">{formatModelSize(m.size_bytes)}</Fact>}
                    {share !== null && <Fact label="Runs on">{share >= 100 ? "GPU" : share === 0 ? "CPU" : `${share}% GPU, ${100 - share}% CPU`}</Fact>}
                    {m.context_length !== null && <Fact label="Context">{formatTokens(m.context_length)} tokens</Fact>}
                    {left !== null && left > 0 && left < 86_400 && <Fact label="Unloads in">{formatDuration(left)}</Fact>}
                  </dl>
                );
              })}
              {memory && (
                <div>
                  <dl>
                    <Fact label="Memory in use">
                      {formatBytes(used)} of {formatBytes(memory.total_bytes)}
                    </Fact>
                  </dl>
                  <div className="mt-1 h-1 overflow-hidden rounded-full bg-line-strong" aria-hidden="true">
                    <div className="h-full bg-parchment" style={{ width: `${Math.round((used / memory.total_bytes) * 100)}%` }} />
                  </div>
                </div>
              )}
              <dl className="space-y-1">
                {runtime.machine.gpu && <Fact label="Graphics">{runtime.machine.gpu.replace(/\((R|TM)\)/g, "").replace(/\s+/g, " ")}</Fact>}
                {runtime.images.installed && <Fact label="Image model">{runtime.images.generating ? "Making an image" : runtime.images.loaded ? "In memory" : "Loads when needed"}</Fact>}
              </dl>
            </>
          )}
          <button type="button" className="link" onClick={onSystem}>
            All system details
          </button>
        </div>
      )}
      <button
        type="button"
        aria-expanded={open}
        onClick={() => setOpen((v) => !v)}
        className="flex w-full items-center gap-2 px-4 py-2.5 text-left text-xs text-parchment hover:bg-charcoal"
      >
        <Dot tone={line.tone} />
        <span className="min-w-0 flex-1 truncate" aria-live="polite">
          {line.text}
        </span>
        <ChevronIcon size={14} className={`shrink-0 text-muted transition-transform ${open ? "" : "rotate-180"}`} />
      </button>
    </section>
  );
}
