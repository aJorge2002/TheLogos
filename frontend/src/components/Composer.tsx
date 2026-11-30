import { useEffect, useRef, type KeyboardEvent } from "react";
import { SendIcon, StopIcon } from "./icons";

interface Props {
  value: string;
  onChange: (value: string) => void;
  onSend: () => void;
  onStop: () => void;
  streaming: boolean;
  disabled: boolean;
  disabledReason?: string;
}

export function Composer({ value, onChange, onSend, onStop, streaming, disabled, disabledReason }: Props) {
  const ref = useRef<HTMLTextAreaElement>(null);

  const placeholder = disabled && disabledReason ? disabledReason : "Ask, reason, explore…";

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

  const canSend = !disabled && !streaming && value.trim().length > 0;

  function onKeyDown(event: KeyboardEvent<HTMLTextAreaElement>) {
    if (event.key === "Enter" && !event.shiftKey && !event.nativeEvent.isComposing) {
      event.preventDefault();
      if (canSend) onSend();
    } else if (event.key === "Escape" && streaming) {
      onStop();
    }
  }

  return (
    <div className="mx-auto w-full max-w-3xl px-4 pb-4 sm:px-6">
      <div className="flex items-end gap-2 rounded-xl border border-line bg-ash p-2 focus-within:border-bronze/60">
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
      <p className="mt-1.5 hidden text-center text-xs text-muted/70 sm:block">
        {streaming ? "Esc to stop" : "Enter to send · Shift+Enter for a new line"} · Conversations are stored locally
      </p>
    </div>
  );
}
