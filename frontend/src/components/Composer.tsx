import { useEffect, useRef, useState, type DragEvent, type KeyboardEvent } from "react";
import type { Attachment } from "../api/types";
import type { Activity } from "../lib/activity";
import { formatDuration, formatTokens } from "../lib/format";
import { AttachmentList } from "./Attachments";
import { PaperclipIcon, SendIcon, StopIcon } from "./icons";
import { Status, useElapsed } from "./ui";

interface Props {
  value: string;
  onChange: (value: string) => void;
  onSend: () => void;
  onStop: () => void;
  streaming: boolean;
  disabled: boolean;
  disabledReason?: string;
  /** Files attached to the next message (already in the library). */
  attachments?: Attachment[];
  /** Upload files and attach them; omit to hide attaching. */
  onAttach?: (files: File[]) => void;
  onRemoveAttachment?: (attachment: Attachment) => void;
  /** Uploads still in progress. */
  attaching?: number;
  /** Tokens the conversation takes up, and the size of the context it runs in (both reported). */
  context?: { used: number; size: number } | null;
  /** What the reply in progress is doing. */
  activity?: Activity | null;
}

/** How full the model's context is. Older messages are condensed before it overflows. */
function ContextMeter({ used, size }: { used: number; size: number }) {
  const percent = Math.min(100, Math.round((used / size) * 100));
  return (
    <span className="flex items-center gap-1.5" title="Tokens in the model's context. The Logos condenses older messages before it fills up.">
      <span className="h-1 w-12 overflow-hidden rounded-full bg-line-strong" aria-hidden="true">
        <span className={`block h-full ${percent >= 80 ? "bg-amber" : "bg-parchment"}`} style={{ width: `${percent}%` }} />
      </span>
      <span className="tabular-nums">
        {formatTokens(used)} of {formatTokens(size)} context
      </span>
    </span>
  );
}

/** What is happening right now, for how long, and which step of the work it is. */
function ActivityLine({ activity }: { activity: Activity }) {
  const seconds = useElapsed(activity.since) ?? 0;
  return (
    <span className="flex min-w-0 items-center gap-2" role="status" aria-live="off">
      <Status tone={activity.phase === "approval" ? "attention" : "working"}>{activity.label}</Status>
      {activity.step !== null && <span className="tabular-nums">step {activity.step}</span>}
      {seconds >= 2 && <span className="tabular-nums">{formatDuration(seconds)}</span>}
      <span className="max-sm:hidden">Esc to stop</span>
    </span>
  );
}

export function Composer({
  value,
  onChange,
  onSend,
  onStop,
  streaming,
  disabled,
  disabledReason,
  attachments = [],
  onAttach,
  onRemoveAttachment,
  attaching = 0,
  context = null,
  activity = null,
}: Props) {
  const ref = useRef<HTMLTextAreaElement>(null);
  const fileInput = useRef<HTMLInputElement>(null);
  const [dragging, setDragging] = useState(false);

  const placeholder = disabled && disabledReason ? disabledReason : attachments.length ? "Say something about it (optional)…" : "Message The Logos";

  useEffect(() => {
    const fit = () => {
      const el = ref.current;
      if (!el) return;
      el.style.height = "auto";
      el.style.height = `${Math.min(el.scrollHeight, 240)}px`;
    };
    fit();
    const frame = requestAnimationFrame(fit); // re-measure once layout has settled
    window.addEventListener("resize", fit);
    return () => {
      cancelAnimationFrame(frame);
      window.removeEventListener("resize", fit);
    };
  }, [value, placeholder]);

  useEffect(() => {
    if (!streaming) ref.current?.focus();
  }, [streaming]);

  const canSend = !disabled && !streaming && attaching === 0 && (value.trim().length > 0 || attachments.length > 0);

  function onKeyDown(event: KeyboardEvent<HTMLTextAreaElement>) {
    if (event.key === "Enter" && !event.shiftKey && !event.nativeEvent.isComposing) {
      event.preventDefault();
      if (canSend) onSend();
    } else if (event.key === "Escape" && streaming) {
      onStop();
    }
  }

  function onDrop(event: DragEvent) {
    if (!onAttach) return;
    event.preventDefault();
    setDragging(false);
    if (event.dataTransfer.files.length) onAttach(Array.from(event.dataTransfer.files));
  }

  return (
    <div className="mx-auto w-full max-w-3xl px-4 pb-4 sm:px-6">
      <div
        onDragOver={(e) => {
          if (!onAttach) return;
          e.preventDefault();
          setDragging(true);
        }}
        onDragLeave={() => setDragging(false)}
        onDrop={onDrop}
        className={`rounded-lg border bg-ash p-1.5 focus-within:border-muted ${dragging ? "border-parchment bg-charcoal" : "border-line-strong"}`}
      >
        {(attachments.length > 0 || attaching > 0) && (
          <div className="px-1 pt-1 pb-2">
            <AttachmentList attachments={attachments} onRemove={onRemoveAttachment} />
            {attaching > 0 && <p className="mt-1 text-xs text-muted">Adding {attaching} file{attaching === 1 ? "" : "s"} to the library…</p>}
          </div>
        )}
        <div className="flex items-end gap-2">
          {onAttach && (
            <>
              <button
                type="button"
                className="icon-btn h-9 w-9"
                onClick={() => fileInput.current?.click()}
                disabled={disabled || streaming}
                aria-label="Attach files"
                title="Attach images or files (they are saved to your Library of Alexandria)"
              >
                <PaperclipIcon size={18} />
              </button>
              <input
                ref={fileInput}
                type="file"
                multiple
                hidden
                accept="image/png,image/jpeg,image/webp,.csv,.tsv,.xlsx,.json,.jsonl,.pdf,.md,.txt"
                aria-label="Files to attach"
                onChange={(e) => {
                  if (e.target.files?.length) onAttach(Array.from(e.target.files));
                  e.target.value = "";
                }}
              />
            </>
          )}
          <textarea
            ref={ref}
            id="composer"
            rows={1}
            value={value}
            onChange={(e) => onChange(e.target.value)}
            onKeyDown={onKeyDown}
            placeholder={placeholder}
            aria-label="Message"
            className="max-h-60 min-h-9 min-w-0 flex-1 resize-none bg-transparent px-1.5 py-1.5 text-[15px] text-ivory placeholder:text-muted focus:outline-none"
          />
          {streaming ? (
            <button type="button" onClick={onStop} className="btn-ghost h-9 shrink-0" aria-label="Stop generating">
              <StopIcon size={14} /> Stop
            </button>
          ) : (
            <button type="button" onClick={onSend} disabled={!canSend} className="btn-primary h-9 w-9 shrink-0 px-0" aria-label="Send message">
              <SendIcon size={18} />
            </button>
          )}
        </div>
      </div>
      <div className="mt-1.5 flex min-h-4 items-center justify-between gap-3 px-1 text-xs text-muted">
        {streaming && activity ? (
          <ActivityLine activity={activity} />
        ) : (
          <span className="max-sm:hidden">{streaming ? "Esc to stop" : "Enter to send, Shift+Enter for a new line"}</span>
        )}
        {context && <ContextMeter {...context} />}
      </div>
    </div>
  );
}
