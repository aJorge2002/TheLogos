import { useEffect, useRef, useState, type ReactNode } from "react";
import type { ReplyStats } from "../api/types";
import { formatMs, formatTokens } from "../lib/format";

/** Tokens the model held at the end of this reply: what it read plus what it wrote. */
export const contextUsed = (s: ReplyStats): number | null => (s.prompt_tokens === undefined ? null : s.prompt_tokens + (s.completion_tokens ?? 0));

/** Speed and time under a reply; the full measurements open on request. */
export function ReplyMetrics({ stats, model }: { stats: ReplyStats; model: string | null }) {
  const [open, setOpen] = useState(false);
  const root = useRef<HTMLSpanElement>(null);
  useEffect(() => {
    if (!open) return;
    const outside = (e: MouseEvent) => !root.current?.contains(e.target as Node) && setOpen(false);
    const escape = (e: KeyboardEvent) => e.key === "Escape" && setOpen(false);
    document.addEventListener("mousedown", outside);
    document.addEventListener("keydown", escape);
    return () => {
      document.removeEventListener("mousedown", outside);
      document.removeEventListener("keydown", escape);
    };
  }, [open]);

  const used = contextUsed(stats);
  const rows: [string, ReactNode][] = [["Total time", formatMs(stats.duration_ms)]];
  if (stats.first_token_ms !== undefined) rows.push(["First token after", formatMs(stats.first_token_ms)]);
  if (stats.load_ms !== undefined && stats.load_ms >= 1000) rows.push(["Loading the model", formatMs(stats.load_ms)]);
  if (stats.read_ms !== undefined) rows.push(["Reading the prompt", formatMs(stats.read_ms)]);
  if (stats.tokens_per_second !== undefined) rows.push(["Writing speed", `${stats.tokens_per_second} tokens/s`]);
  if (stats.prompt_tokens !== undefined) rows.push(["Read", `${stats.prompt_tokens.toLocaleString()} tokens`]);
  if (stats.completion_tokens !== undefined) rows.push(["Written", `${stats.completion_tokens.toLocaleString()} tokens`]);
  if (used !== null && stats.context_size) rows.push(["Context used", `${formatTokens(used)} of ${formatTokens(stats.context_size)}`]);

  return (
    <span ref={root} className="relative">
      <button type="button" aria-expanded={open} title="How this reply was made" className="rounded px-1.5 py-0.5 text-xs text-muted tabular-nums hover:text-ivory" onClick={() => setOpen((v) => !v)}>
        {formatMs(stats.duration_ms)}
        {stats.tokens_per_second !== undefined && `, ${stats.tokens_per_second} tokens/s`}
      </button>
      {open && (
        <span role="dialog" aria-label="Reply details" className="absolute bottom-full left-0 z-20 mb-1 block w-64 rounded-lg border border-line-strong bg-ash px-3 py-2.5 text-xs shadow-2xl">
          {model && <span className="mb-1.5 block font-medium text-ivory">{model}</span>}
          {rows.map(([label, value]) => (
            <span key={label} className="flex justify-between gap-3 py-0.5">
              <span className="text-muted">{label}</span>
              <span className="text-parchment tabular-nums">{value}</span>
            </span>
          ))}
        </span>
      )}
    </span>
  );
}
