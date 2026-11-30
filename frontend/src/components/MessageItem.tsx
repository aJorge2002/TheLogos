import { memo } from "react";
import type { Message } from "../api/types";
import { CopyButton, Markdown } from "./Markdown";

const STATUS_LABEL: Partial<Record<Message["status"], string>> = {
  cancelled: "Stopped",
  interrupted: "Interrupted — the server stopped before this reply finished",
};

export const MessageItem = memo(function MessageItem({ message }: { message: Message }) {
  if (message.role === "user") {
    return (
      <div className="flex justify-end">
        <div className="max-w-[85%] rounded-lg border border-line bg-charcoal px-4 py-2.5 whitespace-pre-wrap text-ivory">
          {message.content}
        </div>
      </div>
    );
  }

  const streaming = message.status === "streaming";
  const thinking = message.thinking?.trim();
  return (
    <article className="group" aria-busy={streaming}>
      <header className="mb-1.5 flex items-center gap-2 text-sm">
        <span className="smallcaps text-bronze">Logos</span>
        {message.model && <span className="font-mono text-xs text-muted">{message.model}</span>}
      </header>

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

      {message.status === "error" && (
        <div role="alert" className="mt-2 rounded-md border border-terracotta/50 bg-terracotta/10 px-3 py-2 text-sm text-terracotta">
          {message.error || "The reply failed."}
        </div>
      )}

      {!streaming && (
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
