import { memo, useLayoutEffect, useRef } from "react";
import type { Approval, Citation, Message } from "../api/types";
import { formatDuration } from "../lib/format";
import { AttachmentList } from "./Attachments";
import { CopyButton, Markdown } from "./Markdown";
import { ReplyMetrics } from "./ReplyMetrics";
import { ToolCallCard } from "./ToolCallCard";
import { useElapsed } from "./ui";
import { RefreshIcon } from "./icons";

const STATUS_LABEL: Partial<Record<Message["status"], string>> = {
  cancelled: "Stopped",
  interrupted: "Interrupted: the server stopped before this reply finished",
};

/** Why a reply was written before the model was done looking. */
const STOPPED: Record<NonNullable<NonNullable<Message["stats"]>["stopped"]>, string> = {
  steps: "Answered with what was found when this reply's steps were used up. Send “continue” for more.",
  time: "Answered with what was found when this reply's time was used up. Send “continue” for more.",
  no_progress: "Answered with what was found: looking further brought nothing new.",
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
  /** The model is in memory; false: it has to load first; null: not known. */
  modelReady?: boolean | null;
  /** Ask the same question again (the last reply only). */
  onRetry?: () => void;
}

/** The model's reasoning: open and following the newest text while it thinks, closed once it answers. */
function Reasoning({ text, since }: { text: string; /** When it started, while it is still reasoning. */ since: string | null }) {
  const box = useRef<HTMLDivElement>(null);
  const following = useRef(true);
  const seconds = useElapsed(since);
  useLayoutEffect(() => {
    if (since && following.current && box.current) box.current.scrollTop = box.current.scrollHeight;
  }, [text, since]);
  return (
    <details className="mb-3 text-[13px]" open={since !== null}>
      <summary className="text-muted select-none hover:text-parchment">
        Reasoning
        {seconds !== null && seconds >= 1 && <span className="ml-2 tabular-nums">{formatDuration(seconds)}</span>}
      </summary>
      <div
        ref={box}
        onScroll={(e) => {
          const el = e.currentTarget;
          following.current = el.scrollHeight - el.scrollTop - el.clientHeight < 40;
        }}
        className="mt-1.5 max-h-72 overflow-y-auto border-l-2 border-line-strong pl-3 leading-relaxed whitespace-pre-wrap text-muted"
      >
        {text}
      </div>
    </details>
  );
}

/** Before the first word: what is known about the wait, and how long it has been. */
function Waiting({ message, ready, continued }: { message: Message; ready: boolean | null; continued: boolean }) {
  const seconds = useElapsed(message.created_at) ?? 0;
  return (
    <p className="flex items-center gap-2 text-[13px] text-muted">
      <span className="caret" aria-label="Generating" />
      {message.final ? "Preparing the answer" : continued ? "Reading the results" : ready === false ? `Loading ${message.model ?? "the model"} into memory` : "Reading the conversation"}
      {seconds >= 3 && <span className="tabular-nums">{Math.floor(seconds)} s</span>}
    </p>
  );
}

/** The passages a reply could cite: Library documents open here, notes open in Obsidian. */
export function Sources({ citations }: { citations: Citation[] }) {
  return (
    <section aria-label="Sources" className="mt-3 border-t border-line pt-2.5 text-xs">
      <h4 className="mb-1 font-medium text-parchment">Sources</h4>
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
              <span className="text-muted"> ({c.kind === "vault" ? `Obsidian, ${c.vault}` : "Library"})</span>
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
  modelReady = null,
  onRetry,
}: Props) {
  if (message.role === "user") {
    return (
      <div className="flex flex-col items-end gap-2">
        {message.attachments && message.attachments.length > 0 && <AttachmentList attachments={message.attachments} />}
        {message.content && (
          <div className="max-w-[85%] rounded-lg bg-charcoal px-3.5 py-2 text-[15px] leading-relaxed break-words whitespace-pre-wrap text-ivory">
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
        <header className="mb-1.5 text-xs text-muted">{message.model ?? "The Logos"}</header>
      )}

      {thinking && (
        <Reasoning text={thinking} since={streaming && !message.content ? message.created_at : null} />
      )}

      {message.content ? (
        <Markdown text={message.content} />
      ) : streaming ? (
        thinking ? <span className="caret" aria-label="Generating" /> : <Waiting message={message} ready={modelReady} continued={continued} />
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

      {!streaming && message.stats?.stopped && calls.length === 0 && <p className="mt-2 text-xs text-muted">{STOPPED[message.stats.stopped]}</p>}

      {message.status === "error" && (
        <div role="alert" className="mt-2 rounded-md border border-terracotta/40 bg-terracotta/5 px-3 py-2 text-[13px] text-terracotta">
          {message.error || "The reply failed."}
        </div>
      )}

      {!streaming && calls.length === 0 && (
        <footer className="mt-1.5 -ml-1.5 flex min-h-6 flex-wrap items-center gap-x-1 text-xs text-muted">
          {STATUS_LABEL[message.status] && <span className="px-1.5">{STATUS_LABEL[message.status]}</span>}
          {message.content && <CopyButton text={message.content} />}
          {onRetry && (
            <button type="button" className="inline-flex items-center gap-1.5 rounded px-1.5 py-0.5 hover:text-ivory" onClick={onRetry} title="Ask the same thing again as a new message">
              <RefreshIcon size={13} /> Ask again
            </button>
          )}
          {message.stats && <ReplyMetrics stats={message.stats} model={message.model} />}
        </footer>
      )}
    </article>
  );
});
