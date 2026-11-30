import type { ModelInfo } from "../api/types";

interface Props {
  models: ModelInfo[];
  value: string | null;
  onChange: (id: string) => void;
  loading: boolean;
  error: string | null;
  disabled?: boolean;
}

export function ModelSelector({ models, value, onChange, loading, error, disabled }: Props) {
  const groups = new Map<string, ModelInfo[]>();
  for (const model of models) {
    const label = model.local ? model.provider_label : `${model.provider_label} (external)`;
    groups.set(label, [...(groups.get(label) ?? []), model]);
  }

  if (loading && models.length === 0) {
    return <span className="text-sm text-muted">Loading models…</span>;
  }
  if (models.length === 0) {
    return (
      <span className="text-sm text-terracotta" title={error ?? undefined}>
        No models available
      </span>
    );
  }

  return (
    <label className="flex min-w-0 items-center gap-2">
      <span className="sr-only">Model</span>
      <select
        value={value ?? ""}
        onChange={(e) => onChange(e.target.value)}
        disabled={disabled}
        title={disabled ? "The model can be changed when generation finishes" : "Model"}
        className="max-w-[46vw] min-w-0 cursor-pointer truncate rounded-md border border-line bg-ash py-1.5 pr-7 pl-2.5 font-mono text-xs text-parchment hover:border-bronze/60 focus:border-bronze focus:outline-none disabled:cursor-not-allowed disabled:opacity-60 sm:max-w-72"
      >
        {[...groups.entries()].map(([label, items]) => (
          <optgroup key={label} label={label}>
            {items.map((model) => (
              <option key={model.id} value={model.id}>
                {model.name}
              </option>
            ))}
          </optgroup>
        ))}
      </select>
    </label>
  );
}
