import { memo } from "react";
import type { Approval, Citation, Message } from "../api/types";
import { AttachmentList } from "./Attachments";
import { CopyButton, Markdown } from "./Markdown";
import { ToolCallCard } from "./ToolCallCard";

const STATUS_LABEL: Partial<Record<Message["status"], string>> = {
  cancelled: "Stopped",
  interrupted: "Interrupted — the server stopped before this reply finished",
};

interface Props {
  message: Message;
  /** Tool results in this conversation, keyed by the call they answer. */
  toolResults?: Record<string, Message>;
  /** Pending approvals, keyed by tool call id. */
  approvals?: Record<string, Approval>;
  deciding?: Record<string, boolean>;
  onDecide?: (approval: Approval, approve: boolean, remember?: boolean) => void;
  /** This conversation is generating right now. */
  live?: boolean;
  /** Continues the previous reply after tool results: no header. */
  continued?: boolean;
}

/** The passages a reply could cite: Library documents open here, notes open in Obsidian. */
export function Sources({ citations }: { citations: Citation[] }) {
  return (
    <section aria-label="Sources" className="mt-3 border-t border-line/60 pt-2 text-xs">
      <h4 className="smallcaps mb-1 text-bronze">Sources</h4>
      <ol className="space-y-0.5">
        {citations.map((c) => (
          <li key={c.n} className="flex gap-1.5">
            <span className="font-mono text-muted">[{c.n}]</span>
            <span className="min-w-0">
              <a
                href={c.url}
                target={c.kind === "library" ? "_blank" : undefined}
                rel="noopener noreferrer"
                className="text-parchment underline decoration-line underline-offset-2 hover:text-ivory"
                title={c.kind === "vault" ? `Open in Obsidian: ${c.ref}` : `Open ${c.title}`}
              >
                {c.title}
              </a>
              {c.heading && <span className="text-muted"> › {c.heading}</span>}
              <span className="text-muted"> · {c.kind === "vault" ? `Obsidian, ${c.vault}` : "Library"}</span>
            </span>
          </li>
        ))}
      </ol>
    </section>
  );
}

export const MessageItem = memo(function MessageItem({
  message,
  toolResults,
  approvals,
  deciding,
  onDecide,
  live = false,
  continued = false,
}: Props) {
  if (message.role === "user") {
    return (
      <div className="flex flex-col items-end gap-2">
        {message.attachments && message.attachments.length > 0 && <AttachmentList attachments={message.attachments} />}
        {message.content && (
          <div className="max-w-[85%] rounded-lg border border-line bg-charcoal px-4 py-2.5 whitespace-pre-wrap text-ivory">
            {message.content}
          </div>
        )}
      </div>
    );
  }

  const streaming = message.status === "streaming";
  const thinking = message.thinking?.trim();
  const calls = message.tool_calls ?? [];
  return (
    <article className={`group ${continued ? "-mt-4" : ""}`} aria-busy={streaming}>
      {!continued && (
        <header className="mb-1.5 flex items-center gap-2 text-sm">
          <span className="smallcaps text-bronze">Logos</span>
          {message.model && <span className="font-mono text-xs text-muted">{message.model}</span>}
        </header>
      )}

      {thinking && (
        <details className="mb-3 rounded-md border border-line/70 bg-ash" open={streaming && !message.content}>
          <summary className="cursor-pointer px-3 py-1.5 text-xs text-muted select-none hover:text-parchment">
            {streaming && !message.content ? "Reasoning…" : "Reasoning"}
          </summary>
          <div className="max-h-72 overflow-y-auto border-t border-line/70 px-3 py-2 text-sm whitespace-pre-wrap text-muted">
            {thinking}
          </div>
        </details>
      )}

      {message.content ? (
        <Markdown text={message.content} />
      ) : streaming ? (
        <p className="text-sm text-muted italic">
          {thinking ? "" : "Contemplating "}
          <span className="caret" aria-label="Generating" />
        </p>
      ) : null}
      {streaming && message.content && <span className="caret ml-0.5" aria-hidden="true" />}

      {calls.map((call) => (
        <ToolCallCard
          key={call.id}
          call={call}
          result={toolResults?.[call.id]}
          approval={approvals?.[call.id]}
          deciding={approvals?.[call.id] ? deciding?.[approvals[call.id].id] : false}
          live={live}
          onDecide={onDecide}
        />
      ))}

      {message.content && calls.length === 0 && message.citations && message.citations.length > 0 && (
        <Sources citations={message.citations} />
      )}

      {message.status === "error" && (
        <div role="alert" className="mt-2 rounded-md border border-terracotta/50 bg-terracotta/10 px-3 py-2 text-sm text-terracotta">
          {message.error || "The reply failed."}
        </div>
      )}

      {!streaming && (STATUS_LABEL[message.status] || message.content) && (
        <footer className="mt-1.5 flex min-h-6 items-center gap-3 text-xs text-muted">
          {STATUS_LABEL[message.status] && <span className="italic">{STATUS_LABEL[message.status]}</span>}
          {message.content && (
            <span className="opacity-0 transition-opacity group-hover:opacity-100 focus-within:opacity-100">
              <CopyButton text={message.content} />
            </span>
          )}
        </footer>
      )}
    </article>
  );
});
