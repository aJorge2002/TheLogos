import { Component, useEffect, useState, type ReactNode } from "react";
import { CloseIcon } from "./icons";

/** The states anything in The Logos can be in; one colour each (see index.css). */
export type Tone = "idle" | "working" | "attention" | "ok" | "error";

const DOT: Record<Tone, string> = {
  idle: "bg-muted/60",
  working: "bg-bronze dot-working",
  attention: "bg-amber",
  ok: "bg-olive",
  error: "bg-terracotta",
};
const TEXT: Record<Tone, string> = {
  idle: "text-muted",
  working: "text-bronze-bright",
  attention: "text-amber",
  ok: "text-olive",
  error: "text-terracotta",
};

export function Dot({ tone }: { tone: Tone }) {
  return <span aria-hidden="true" className={`inline-block h-2 w-2 shrink-0 rounded-full ${DOT[tone]}`} />;
}

export function Status({ tone, children }: { tone: Tone; children: ReactNode }) {
  return (
    <span className={`inline-flex shrink-0 items-center gap-1.5 text-xs whitespace-nowrap ${TEXT[tone]}`}>
      <Dot tone={tone} />
      {children}
    </span>
  );
}

/** The bar at the top of every workspace: where you are, and what you can do here. */
export function PageHeader({ title, detail, children, menu }: { title: ReactNode; detail?: ReactNode; children?: ReactNode; menu?: ReactNode }) {
  return (
    <header className="flex h-13 shrink-0 items-center gap-3 border-b border-line px-3 sm:px-5">
      {menu}
      <div className="flex min-w-0 flex-1 items-baseline gap-3">
        <h1 className="flex min-w-0 items-center gap-2 truncate text-sm font-semibold text-ivory">{title}</h1>
        {detail && <span className="hidden min-w-0 truncate text-xs text-muted lg:inline">{detail}</span>}
      </div>
      {children}
    </header>
  );
}

export function Tabs<T extends string>({ tabs, value, onChange, label }: { tabs: { key: T; label: string }[]; value: T; onChange: (key: T) => void; label: string }) {
  return (
    <div role="tablist" aria-label={label} className="flex shrink-0 gap-4 overflow-x-auto">
      {tabs.map((t) => (
        <button
          key={t.key}
          role="tab"
          type="button"
          aria-selected={value === t.key}
          onClick={() => onChange(t.key)}
          className={`-mb-px shrink-0 border-b-2 py-2.5 text-[13px] ${value === t.key ? "border-ivory font-medium text-ivory" : "border-transparent text-muted hover:text-parchment"}`}
        >
          {t.label}
        </button>
      ))}
    </div>
  );
}

/** Nothing here yet: says so, and what to do about it. */
export function EmptyState({ title, children, action }: { title: string; children?: ReactNode; action?: ReactNode }) {
  return (
    <div className="mx-auto max-w-md px-4 py-14 text-center">
      <p className="text-sm font-medium text-ivory">{title}</p>
      {children && <div className="mt-1 text-[13px] leading-relaxed text-muted">{children}</div>}
      {action && <div className="mt-4 flex justify-center">{action}</div>}
    </div>
  );
}

/** Placeholder rows, shown only if loading takes long enough to notice. */
export function Loading({ label = "Loading", rows = 3 }: { label?: string; rows?: number }) {
  const [show, setShow] = useState(false);
  useEffect(() => {
    const timer = window.setTimeout(() => setShow(true), 250);
    return () => window.clearTimeout(timer);
  }, []);
  return (
    <div role="status" aria-label={label} className={`space-y-3 py-2 ${show ? "" : "invisible"}`}>
      {Array.from({ length: rows }, (_, i) => (
        <div key={i} className="h-4 rounded bg-charcoal" style={{ width: `${[72, 54, 63, 40][i % 4]}%` }} />
      ))}
    </div>
  );
}

const NOTICE: Record<"info" | "attention" | "error" | "ok", string> = {
  info: "border-line-strong bg-ash text-parchment",
  ok: "border-olive/40 bg-olive/5 text-parchment",
  attention: "border-amber/40 bg-amber/5 text-amber",
  error: "border-terracotta/40 bg-terracotta/5 text-terracotta",
};

/** One message about something that happened, with an optional way to fix or dismiss it. */
export function Notice({ tone, children, action, onDismiss }: { tone: keyof typeof NOTICE; children: ReactNode; action?: ReactNode; onDismiss?: () => void }) {
  return (
    <div role={tone === "error" ? "alert" : "status"} className={`flex items-start gap-3 rounded-md border px-3 py-2 text-[13px] ${NOTICE[tone]}`}>
      <div className="min-w-0 flex-1 break-words">{children}</div>
      {action}
      {onDismiss && (
        <button type="button" className="shrink-0 pt-0.5 opacity-70 hover:opacity-100" onClick={onDismiss} aria-label={tone === "error" ? "Dismiss error" : "Dismiss notice"}>
          <CloseIcon size={14} />
        </button>
      )}
    </div>
  );
}

/** Seconds since ``from``, counting up while mounted. */
export function useElapsed(from: string | null | undefined): number | null {
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    if (!from) return;
    setNow(Date.now());
    const timer = window.setInterval(() => setNow(Date.now()), 1000);
    return () => window.clearInterval(timer);
  }, [from]);
  return from ? Math.max(0, (now - new Date(from).getTime()) / 1000) : null;
}

/** A fault in one workspace stays there: the sidebar and the others keep working. */
export class ErrorBoundary extends Component<{ children: ReactNode; /** Going elsewhere clears the fault. */ resetOn: string }, { error: Error | null }> {
  state = { error: null as Error | null };
  static getDerivedStateFromError(error: Error) {
    return { error };
  }
  componentDidUpdate(before: { resetOn: string }) {
    if (this.state.error && before.resetOn !== this.props.resetOn) this.setState({ error: null });
  }
  render() {
    if (!this.state.error) return this.props.children;
    return (
      <div className="mx-auto w-full max-w-2xl p-6">
        <Notice
          tone="error"
          action={
            <button type="button" className="btn-ghost btn-small shrink-0" onClick={() => this.setState({ error: null })}>
              Try again
            </button>
          }
        >
          This page could not be shown: {this.state.error.message}
        </Notice>
      </div>
    );
  }
}
