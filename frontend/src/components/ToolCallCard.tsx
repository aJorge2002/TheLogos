import type { Approval, Message, ToolCall } from "../api/types";
import { AttachmentList } from "./Attachments";
import { useFileUrl } from "./files";
import { CodeBlock } from "./Markdown";

const LABELS: Record<string, { title: string; ask: string }> = {
  current_time: { title: "Check the time", ask: "check the date and time" },
  list_directory: { title: "List a folder", ask: "list this folder" },
  read_file: { title: "Read a file", ask: "read this file" },
  write_file: { title: "Write a file", ask: "write this file" },
  run_python: { title: "Run Python", ask: "run this Python script" },
  run_command: { title: "Run a command", ask: "run this PowerShell command" },
  generate_image: { title: "Create an image", ask: "create this image" },
  compose_marketing: { title: "Compose a marketing image", ask: "compose this marketing image" },
  library_catalog: { title: "Check the library", ask: "list your library" },
  search_knowledge: { title: "Search your knowledge", ask: "search your documents and notes" },
  remember: { title: "Remember", ask: "remember this" },
  list_notes: { title: "List notes", ask: "list your notes" },
  read_note: { title: "Read a note", ask: "read this note" },
  write_note: { title: "Write a note", ask: "write this note in your vault" },
  propose_plan: { title: "Propose a plan", ask: "propose this plan" },
};

/** Opens the Plans window (App listens), e.g. from a proposed plan in the chat. */
export const OPEN_PLANS_EVENT = "logos:open-plans";

/** Arguments shown as a code block rather than inline. */
const CODE_ARGUMENTS: Record<string, { name: string; language: string }> = {
  run_python: { name: "code", language: "python" },
  run_command: { name: "command", language: "powershell" },
  write_file: { name: "content", language: "text" },
  write_note: { name: "content", language: "markdown" },
};

const PREVIEW_CHARS = 4000;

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
  onDecide?: (approval: Approval, approve: boolean, remember?: boolean) => void;
}

export function ToolCallCard({ call, result, approval, deciding, live, onDecide }: Props) {
  const fileUrl = useFileUrl();
  const label = LABELS[call.name] ?? { title: call.name, ask: `use ${call.name}` };
  const state = toolState(result, approval, live);
  const style =
    state === "running" && (call.name === "generate_image" || call.name === "compose_marketing")
      ? { label: call.name === "generate_image" ? "Creating… (about 40 s; high quality ≈ 1.5 min)" : "Composing…", className: "text-bronze-bright" }
      : STATE_STYLE[state];
  const references = ["reference_image", "image", "logo"]
    .map((key) => call.arguments?.[key])
    .filter((value): value is number => typeof value === "number");
  const code = CODE_ARGUMENTS[call.name];
  const args = Object.entries(call.arguments ?? {}).filter(([name]) => name !== code?.name);
  const codeText = code ? call.arguments?.[code.name] : undefined;
  const safeguard = approval && approval.kind !== "rule";

  return (
    <div
      className={`my-2 rounded-md border px-3 py-2 ${
        state === "awaiting" ? (safeguard ? "border-amber/70 bg-amber/5" : "border-bronze/70 bg-bronze/5") : "border-line bg-ash"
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

      {references.length > 0 && (
        <div className="mt-1.5 flex gap-2">
          {references.map((id) => (
            <a key={id} href={fileUrl(id)} target="_blank" rel="noopener noreferrer" title={`Library item ${id}`}>
              <img src={fileUrl(id)} alt={`Reference image ${id}`} className="h-14 w-14 rounded border border-line object-cover" />
            </a>
          ))}
        </div>
      )}

      {typeof codeText === "string" && (
        <CodeBlock
          code={codeText.length > PREVIEW_CHARS ? `${codeText.slice(0, PREVIEW_CHARS)}\n… (${codeText.length.toLocaleString()} characters in total)` : codeText}
          language={code?.language}
        />
      )}

      {approval && (
        <div className="mt-3 border-t border-line/70 pt-3" role="group" aria-label="Approval request">
          <p className="text-sm text-ivory">Allow The Logos to {label.ask}?</p>
          <p className={`mt-0.5 text-xs ${safeguard ? "text-amber" : "text-muted"}`}>
            {approval.reason}
            {approval.risk !== "read" && !safeguard
              ? ` · ${approval.risk === "execute" ? "Runs code on this computer" : call.name === "remember" ? "Kept in every future chat" : "Changes files"}`
              : ""}
          </p>
          <div className="mt-2.5 flex flex-wrap justify-end gap-2">
            <button type="button" className="btn-ghost" disabled={deciding} onClick={() => onDecide?.(approval, false)}>
              Deny
            </button>
            {approval.kind === "rule" && (
              <button
                type="button"
                className="btn-ghost"
                disabled={deciding}
                onClick={() => onDecide?.(approval, true, true)}
                title="Run this tool without asking for the rest of this conversation. Safeguards still ask."
              >
                Allow for this conversation
              </button>
            )}
            <button type="button" className="btn-primary" disabled={deciding} onClick={() => onDecide?.(approval, true)}>
              Allow once
            </button>
          </div>
        </div>
      )}

      {result?.attachments && result.attachments.length > 0 && (
        <div className="mt-2">
          <AttachmentList attachments={result.attachments} size="large" />
        </div>
      )}

      {call.name === "propose_plan" && state === "done" && (
        <button type="button" className="btn-primary mt-2 py-1 text-sm" onClick={() => window.dispatchEvent(new Event(OPEN_PLANS_EVENT))}>
          Review plan
        </button>
      )}

      {result && (
        <details className="mt-1.5" open={state === "done" && (call.name === "run_python" || call.name === "run_command")}>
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
