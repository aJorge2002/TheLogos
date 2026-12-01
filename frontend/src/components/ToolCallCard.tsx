import type { Approval, Message, ToolCall } from "../api/types";

const LABELS: Record<string, { title: string; ask: string }> = {
  current_time: { title: "Check the time", ask: "check the date and time" },
  list_directory: { title: "List a folder", ask: "list this folder" },
  read_file: { title: "Read a file", ask: "read this file" },
};

export type ToolState = "awaiting" | "running" | "done" | "failed" | "denied" | "not-run";

export function toolState(result: Message | undefined, approval: Approval | undefined, live: boolean): ToolState {
  if (approval) return "awaiting";
  if (!result) return live ? "running" : "not-run";
  if (result.status === "complete") return "done";
  return /was not run/.test(result.content) ? "denied" : "failed";
}

const STATE_STYLE: Record<ToolState, { label: string; className: string }> = {
  awaiting: { label: "Awaiting your approval", className: "text-bronze-bright" },
  running: { label: "Running…", className: "text-muted" },
  done: { label: "Done", className: "text-olive" },
  failed: { label: "Failed", className: "text-terracotta" },
  denied: { label: "Not run", className: "text-amber" },
  "not-run": { label: "Stopped", className: "text-muted" },
};

function Argument({ name, value }: { name: string; value: unknown }) {
  const text = typeof value === "string" ? value : JSON.stringify(value);
  return (
    <div className="flex min-w-0 gap-2 text-xs">
      <span className="shrink-0 text-muted">{name}</span>
      <span className="min-w-0 font-mono break-all text-parchment">{text}</span>
    </div>
  );
}

interface Props {
  call: ToolCall;
  result?: Message;
  approval?: Approval;
  deciding?: boolean;
  live: boolean;
  onDecide?: (approval: Approval, approve: boolean) => void;
}

export function ToolCallCard({ call, result, approval, deciding, live, onDecide }: Props) {
  const label = LABELS[call.name] ?? { title: call.name, ask: `use ${call.name}` };
  const state = toolState(result, approval, live);
  const style = STATE_STYLE[state];
  const args = Object.entries(call.arguments ?? {});

  return (
    <div
      className={`my-2 rounded-md border px-3 py-2 ${
        state === "awaiting" ? "border-bronze/70 bg-bronze/5" : "border-line bg-ash"
      }`}
      data-testid="tool-call"
    >
      <div className="flex items-center gap-2 text-sm">
        <span className="smallcaps text-bronze">Tool</span>
        <span className="text-ivory">{label.title}</span>
        <span className="font-mono text-xs text-muted">{call.name}</span>
        <span className={`ml-auto text-xs ${style.className}`}>{style.label}</span>
      </div>

      {args.length > 0 && (
        <div className="mt-1.5 space-y-0.5">
          {args.map(([name, value]) => (
            <Argument key={name} name={name} value={value} />
          ))}
        </div>
      )}

      {approval && (
        <div className="mt-3 border-t border-line/70 pt-3" role="group" aria-label="Approval request">
          <p className="text-sm text-ivory">Allow The Logos to {label.ask}?</p>
          <p className="mt-0.5 text-xs text-muted">
            {approval.reason} · {approval.risk === "read" ? "Read-only" : `Risk: ${approval.risk}`}
          </p>
          <div className="mt-2.5 flex justify-end gap-2">
            <button type="button" className="btn-ghost" disabled={deciding} onClick={() => onDecide?.(approval, false)}>
              Deny
            </button>
            <button type="button" className="btn-primary" disabled={deciding} onClick={() => onDecide?.(approval, true)}>
              Allow once
            </button>
          </div>
        </div>
      )}

      {result && (
        <details className="mt-1.5">
          <summary className="cursor-pointer text-xs text-muted select-none hover:text-parchment">
            {state === "done" ? `Result · ${result.content.length.toLocaleString()} characters` : result.content}
          </summary>
          {state === "done" && (
            <pre className="mt-1.5 max-h-64 overflow-auto rounded border border-line/70 bg-[#0b0b0b] p-2 font-mono text-[0.78rem] leading-relaxed whitespace-pre-wrap text-parchment">
              {result.content}
            </pre>
          )}
        </details>
      )}
    </div>
  );
}
