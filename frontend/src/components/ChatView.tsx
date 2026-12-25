import { Fragment, useEffect, useLayoutEffect, useMemo, useRef, type ReactNode } from "react";
import type { Approval, Message, Summary } from "../api/types";
import { LogosMark } from "./icons";
import { Loading } from "./ui";
import { MessageItem } from "./MessageItem";
import { SummaryDivider } from "./SummaryDivider";

interface Props {
  conversationId: number | null;
  messages: Message[];
  loading: boolean;
  /** This conversation is generating right now. */
  live?: boolean;
  approvals?: Record<string, Approval>;
  deciding?: Record<string, boolean>;
  onDecide?: (approval: Approval, approve: boolean, remember?: boolean) => void;
  /** An incognito chat: nothing in it is saved. */
  incognito?: boolean;
  /** Where earlier messages were condensed for the model. */
  summaries?: Summary[];
  /** The chosen model is in memory (null: not known). */
  modelReady?: boolean | null;
  /** Send this message again as a new one. */
  onRetry?: (message: Message) => void;
  /** Shown while a chat is empty: things to start with. */
  start?: ReactNode;
}

export function ChatView({ conversationId, messages, loading, live = false, approvals, deciding, onDecide, incognito = false, summaries = [], modelReady = null, onRetry, start }: Props) {
  const scroller = useRef<HTMLDivElement>(null);
  const pinned = useRef(true);

  // Tool results are shown inside the card of the call they answer, not as messages.
  const { visible, results, continued, retry } = useMemo(() => {
    const results: Record<string, Message> = {};
    const continued = new Set<number>();
    const visible: Message[] = [];
    messages.forEach((m, i) => {
      if (m.role === "tool") {
        if (m.tool_call_id) results[m.tool_call_id] = m;
        return;
      }
      if (m.role === "assistant" && messages[i - 1]?.role === "tool") continued.add(m.id);
      visible.push(m);
    });
    // Only the last reply can be asked again, by repeating the message it answered.
    const last = visible[visible.length - 1];
    const retry = last?.role === "assistant" ? [...visible].reverse().find((m) => m.role === "user") : undefined;
    return { visible, results, continued, retry };
  }, [messages]);

  // Each divider goes after the last visible message it covers (tool results are not shown).
  const dividers = useMemo(() => {
    const after = new Map<number, Summary[]>();
    for (const summary of summaries) {
      const covered = visible.filter((m) => m.id <= summary.through_message_id);
      const anchor = covered[covered.length - 1];
      if (anchor) after.set(anchor.id, [...(after.get(anchor.id) ?? []), summary]);
    }
    return after;
  }, [summaries, visible]);

  // Follow the stream while the reader is at the bottom; leave them alone if they scrolled up.
  useLayoutEffect(() => {
    const el = scroller.current;
    if (el && pinned.current) el.scrollTop = el.scrollHeight;
  }, [messages, approvals]);

  useEffect(() => {
    pinned.current = true;
    const el = scroller.current;
    if (el) el.scrollTop = el.scrollHeight;
  }, [conversationId]);

  return (
    <div
      ref={scroller}
      className="flex-1 overflow-y-auto"
      onScroll={(e) => {
        const el = e.currentTarget;
        pinned.current = el.scrollHeight - el.scrollTop - el.clientHeight < 80;
      }}
    >
      {loading ? (
        <div className="mx-auto max-w-3xl px-6 py-8">
          <Loading label="Opening the chat" rows={4} />
        </div>
      ) : messages.length === 0 ? (
        <div className="mx-auto flex min-h-full max-w-3xl flex-col justify-end px-4 pt-10 pb-6 sm:px-6">
          <LogosMark size={36} />
          <h2 className="mt-4 text-lg font-semibold text-ivory">{incognito ? "Incognito chat" : "What are you working on?"}</h2>
          <p className="mt-1 max-w-lg text-[13px] leading-relaxed text-muted">
            {incognito
              ? "Nothing from this chat is saved: not the messages, not your files, not the images. It is deleted when you leave it."
              : "The model runs on this computer. Your messages, files and notes stay here."}
          </p>
          {!incognito && start}
        </div>
      ) : (
        <div className="mx-auto max-w-3xl space-y-7 px-4 py-6 sm:px-6" role="log" aria-live="polite">
          {visible.map((m) => (
            <Fragment key={m.id}>
              <MessageItem
                message={m}
                toolResults={results}
                approvals={approvals}
                deciding={deciding}
                onDecide={onDecide}
                live={live}
                continued={continued.has(m.id)}
                modelReady={modelReady}
                onRetry={onRetry && retry && !live && m === visible[visible.length - 1] ? () => onRetry(retry) : undefined}
              />
              {dividers.get(m.id)?.map((summary) => <SummaryDivider key={`summary-${summary.id}`} summary={summary} />)}
            </Fragment>
          ))}
        </div>
      )}
    </div>
  );
}
