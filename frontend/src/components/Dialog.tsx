import { useEffect, useRef, type ReactNode } from "react";
import { CloseIcon } from "./icons";

interface DialogProps {
  title: string;
  onClose: () => void;
  children: ReactNode;
  wide?: boolean;
}

export function Dialog({ title, onClose, children, wide }: DialogProps) {
  const panel = useRef<HTMLDivElement>(null);
  // Kept in a ref: the page behind re-renders often, and that must not take the focus from a field.
  const close = useRef(onClose);
  close.current = onClose;

  useEffect(() => {
    const previous = document.activeElement as HTMLElement | null;
    panel.current?.focus();
    const onKey = (event: KeyboardEvent) => {
      if (event.key === "Escape") close.current();
      if (event.key !== "Tab" || !panel.current) return;
      // Keep Tab inside the dialog: what is behind it cannot be used while it is open.
      const inside = [...panel.current.querySelectorAll<HTMLElement>("a[href], button:not(:disabled), input:not(:disabled), select:not(:disabled), textarea:not(:disabled), summary")];
      const [first, last] = [inside[0], inside[inside.length - 1]];
      const at = document.activeElement;
      if (event.shiftKey && (at === first || at === panel.current)) {
        event.preventDefault();
        last?.focus();
      } else if (!event.shiftKey && (at === last || !panel.current.contains(at))) {
        event.preventDefault();
        first?.focus();
      }
    };
    window.addEventListener("keydown", onKey);
    return () => {
      window.removeEventListener("keydown", onKey);
      previous?.focus?.();
    };
  }, []);

  return (
    <div className="fixed inset-0 z-50 flex items-end justify-center bg-black/70 sm:items-center sm:p-6" onMouseDown={onClose}>
      <div
        ref={panel}
        role="dialog"
        aria-modal="true"
        aria-label={title}
        tabIndex={-1}
        onMouseDown={(e) => e.stopPropagation()}
        className={`flex w-full flex-col rounded-t-lg border border-line-strong bg-ash shadow-2xl focus:outline-none sm:rounded-lg ${
          wide ? "h-[92vh] sm:h-[80vh] sm:max-w-4xl" : "max-h-[92vh] sm:max-w-md"
        }`}
      >
        <div className="flex items-center justify-between border-b border-line py-2 pr-3 pl-5">
          <h2 className="text-sm font-semibold text-ivory">{title}</h2>
          <button type="button" className="icon-btn" onClick={onClose} aria-label="Close">
            <CloseIcon />
          </button>
        </div>
        <div className={wide ? "flex min-h-0 flex-1 flex-col" : "overflow-y-auto"}>{children}</div>
      </div>
    </div>
  );
}

interface ConfirmProps {
  title: string;
  message: ReactNode;
  confirmLabel: string;
  onConfirm: () => void;
  onCancel: () => void;
  busy?: boolean;
}

export function ConfirmDialog({ title, message, confirmLabel, onConfirm, onCancel, busy }: ConfirmProps) {
  return (
    <Dialog title={title} onClose={onCancel}>
      <div className="space-y-5 px-5 py-4">
        <div className="text-sm leading-relaxed text-parchment">{message}</div>
        <div className="flex justify-end gap-2">
          <button type="button" className="btn-ghost" onClick={onCancel}>
            Cancel
          </button>
          <button type="button" className="btn-danger" onClick={onConfirm} disabled={busy}>
            {busy ? "Deleting…" : confirmLabel}
          </button>
        </div>
      </div>
    </Dialog>
  );
}
