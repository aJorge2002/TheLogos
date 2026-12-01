import { memo } from "react";
import type { Approval, Message } from "../api/types";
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
