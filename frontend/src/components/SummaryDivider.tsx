import { useState } from "react";
import type { Summary } from "../api/types";

/** Marks where earlier messages were condensed for the model. Everything above stays visible. */
export function SummaryDivider({ summary }: { summary: Summary }) {
  const [open, setOpen] = useState(false);
  return (
    <div data-testid="summary-divider" className="text-xs text-muted">
      <div className="flex items-center gap-3">
        <span className="h-px flex-1 bg-line" />
        <span>Earlier messages condensed for the model</span>
        <button
          type="button"
          className="rounded px-1 underline-offset-2 hover:text-parchment hover:underline"
          aria-expanded={open}
          onClick={() => setOpen((v) => !v)}
        >
          {open ? "Hide summary" : "Show summary"}
        </button>
        <span className="h-px flex-1 bg-line" />
      </div>
      {open && (
        <div className="mt-3 rounded-md border border-line bg-ash px-3 py-2 text-sm whitespace-pre-wrap text-parchment">
          {summary.content}
        </div>
      )}
    </div>
  );
}
