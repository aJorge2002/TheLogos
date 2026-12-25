import { useEffect, useRef, useState, type KeyboardEvent } from "react";
import type { ModelInfo, Runtime } from "../api/types";
import { formatModelSize } from "../lib/format";
import { CheckIcon, ChevronIcon } from "./icons";

interface Props {
  models: ModelInfo[];
  value: string | null;
  onChange: (id: string) => void;
  loading: boolean;
  error: string | null;
  disabled?: boolean;
  /** Models in memory now: they answer without a loading wait. */
  loaded?: Runtime["models"];
}

/** What is known about a model: its size in parameters, how it is compressed, its size on disk. */
export function modelFacts(model: ModelInfo): string {
  const { parameter_size, quantization_level } = model.details?.details ?? {};
  const size = model.details?.size;
  return [parameter_size && `${parameter_size} parameters`, quantization_level, size ? formatModelSize(size) : null].filter(Boolean).join(", ");
}

export function ModelSelector({ models, value, onChange, loading, error, disabled, loaded = [] }: Props) {
  const [open, setOpen] = useState(false);
  const root = useRef<HTMLDivElement>(null);
  const list = useRef<HTMLUListElement>(null);
  const active = models.find((m) => m.id === value) ?? null;
  const inMemory = (m: ModelInfo) => loaded.some((l) => l.provider === m.provider && l.name === m.name);

  useEffect(() => {
    if (!open) return;
    const outside = (e: MouseEvent) => {
      if (!root.current?.contains(e.target as Node)) setOpen(false);
    };
    document.addEventListener("mousedown", outside);
    (list.current?.querySelector<HTMLElement>("[aria-selected=true]") ?? list.current?.querySelector<HTMLElement>("[role=option]"))?.focus();
    return () => document.removeEventListener("mousedown", outside);
  }, [open]);

  if (loading && models.length === 0) return <span className="text-xs text-muted">Finding models…</span>;
  if (models.length === 0) {
    return (
      <span className="text-xs text-terracotta" title={error ?? undefined}>
        No models available
      </span>
    );
  }

  const close = () => {
    setOpen(false);
    root.current?.querySelector("button")?.focus();
  };
  const onKeyDown = (event: KeyboardEvent) => {
    if (event.key === "Escape") {
      event.stopPropagation();
      close();
      return;
    }
    const step = { ArrowDown: 1, ArrowUp: -1 }[event.key];
    if (!step) return;
    event.preventDefault();
    const options = [...(list.current?.querySelectorAll<HTMLElement>("[role=option]") ?? [])];
    options[(options.indexOf(document.activeElement as HTMLElement) + step + options.length) % options.length]?.focus();
  };

  return (
    <div ref={root} className="relative min-w-0">
      <button
        type="button"
        aria-haspopup="listbox"
        aria-expanded={open}
        aria-label={`Model: ${active?.name ?? "none"}`}
        disabled={disabled}
        title={disabled ? "The model can be changed when the reply is finished" : undefined}
        onClick={() => setOpen((v) => !v)}
        className="btn-ghost max-w-[46vw] min-w-0 sm:max-w-72"
      >
        <span className="truncate">{active?.name ?? "Choose a model"}</span>
        <ChevronIcon size={14} className="shrink-0 text-muted" />
      </button>
      {open && (
        <ul
          ref={list}
          role="listbox"
          aria-label="Model"
          onKeyDown={onKeyDown}
          className="absolute right-0 z-30 mt-1 max-h-[70vh] w-80 max-w-[90vw] overflow-y-auto rounded-lg border border-line-strong bg-ash p-1 shadow-2xl"
        >
          {models.map((m) => (
            <li
              key={m.id}
              role="option"
              aria-selected={m.id === value}
              tabIndex={-1}
              onClick={() => {
                onChange(m.id);
                close();
              }}
              onKeyDown={(e) => {
                if (e.key !== "Enter" && e.key !== " ") return;
                e.preventDefault();
                onChange(m.id);
                close();
              }}
              className="flex cursor-pointer items-start gap-2 rounded-md px-2.5 py-2 hover:bg-charcoal focus:bg-charcoal focus:outline-none"
            >
              <span className="min-w-0 flex-1">
                <span className="flex items-center gap-2 text-[13px] text-ivory">
                  <span className="truncate">{m.name}</span>
                  {inMemory(m) && <span className="shrink-0 text-[11px] text-olive">in memory</span>}
                </span>
                <span className="block text-xs text-muted">
                  {modelFacts(m) || m.provider_label}
                  {!m.local && <span className="text-amber"> External: messages leave this computer</span>}
                </span>
              </span>
              {m.id === value && <CheckIcon size={14} className="mt-0.5 shrink-0 text-ivory" />}
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
