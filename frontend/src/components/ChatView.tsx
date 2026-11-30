import { useEffect, useLayoutEffect, useRef } from "react";
import type { Message } from "../api/types";
import { LogosMark } from "./icons";
import { MessageItem } from "./MessageItem";

interface Props {
  conversationId: number | null;
  messages: Message[];
  loading: boolean;
}

export function ChatView({ conversationId, messages, loading }: Props) {
  const scroller = useRef<HTMLDivElement>(null);
  const pinned = useRef(true);

  // Follow the stream while the reader is at the bottom; leave them alone if they scrolled up.
  useLayoutEffect(() => {
    const el = scroller.current;
    if (el && pinned.current) el.scrollTop = el.scrollHeight;
  }, [messages]);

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
        <p className="mx-auto max-w-3xl px-6 py-10 text-sm text-muted">Recalling conversation…</p>
      ) : messages.length === 0 ? (
        <div className="flex h-full flex-col items-center justify-center px-6 text-center">
          <LogosMark size={56} />
          <h1 className="mt-6 font-serif text-3xl tracking-[0.3em] text-ivory">ΛΟΓΟΣ</h1>
          <p className="mt-2 text-xs tracking-[0.3em] text-muted uppercase">Reason · Wisdom · Action</p>
          <p className="mt-8 max-w-sm font-serif text-parchment/80 italic">
            Begin a dialogue. Everything stays on this computer.
          </p>
        </div>
      ) : (
        <div className="mx-auto max-w-3xl space-y-7 px-4 py-8 sm:px-6" role="log" aria-live="polite">
          {messages.map((m) => (
            <MessageItem key={m.id} message={m} />
          ))}
        </div>
      )}
    </div>
  );
}
