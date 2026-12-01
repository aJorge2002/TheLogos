import { useEffect, useRef, useState, type DragEvent, type KeyboardEvent } from "react";
import type { Attachment } from "../api/types";
import { AttachmentList } from "./Attachments";
import { PaperclipIcon, SendIcon, StopIcon } from "./icons";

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
}: Props) {
  const ref = useRef<HTMLTextAreaElement>(null);
  const fileInput = useRef<HTMLInputElement>(null);
  const [dragging, setDragging] = useState(false);

  const placeholder = disabled && disabledReason ? disabledReason : attachments.length ? "Say something about it (optional)…" : "Ask, reason, explore…";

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
        className={`rounded-xl border bg-ash p-2 focus-within:border-bronze/60 ${dragging ? "border-bronze bg-bronze/5" : "border-line"}`}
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
                className="icon-btn h-10 w-10 shrink-0"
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
            className="max-h-60 min-h-10 flex-1 resize-none bg-transparent px-2 py-2 text-ivory placeholder:text-muted/70 focus:outline-none"
          />
          {streaming ? (
            <button type="button" onClick={onStop} className="btn-ghost h-10 shrink-0" aria-label="Stop generating">
              <StopIcon size={14} /> Stop
            </button>
          ) : (
            <button type="button" onClick={onSend} disabled={!canSend} className="btn-primary h-10 w-10 shrink-0 px-0" aria-label="Send message">
              <SendIcon size={18} />
            </button>
          )}
        </div>
      </div>
      <p className="mt-1.5 hidden text-center text-xs text-muted/70 sm:block">
        {streaming ? "Esc to stop" : "Enter to send · Shift+Enter for a new line"} · Conversations are stored locally
      </p>
    </div>
  );
}
