import { useState, type FormEvent, type ReactNode } from "react";
import type { ModelInfo, Settings, SystemStatus } from "../api/types";
import { formatBytes, formatDuration } from "../lib/format";
import { Dialog } from "./Dialog";
import { RefreshIcon } from "./icons";
import { BrandPanel } from "./BrandPanel";
import { KnowledgePanel } from "./KnowledgePanel";
import { PhonePanel } from "./PhonePanel";
import { ActivityPanel, PermissionsPanel } from "./PraxisSettings";

export type SettingsTab = "preferences" | "knowledge" | "brand" | "permissions" | "activity" | "system";

const TABS: { key: SettingsTab; label: string }[] = [
  { key: "preferences", label: "Model and prompt" },
  { key: "knowledge", label: "Knowledge" },
  { key: "permissions", label: "Tool permissions" },
  { key: "activity", label: "Tool activity" },
  { key: "brand", label: "Brand" },
  { key: "system", label: "System" },
];

interface Props {
  initialTab: SettingsTab;
  settings: Settings | null;
  models: ModelInfo[];
  modelsError: string | null;
  status: SystemStatus | null;
  backendDown: boolean;
  activeModel: ModelInfo | null;
  onSave: (changes: Partial<Settings>) => Promise<Settings>;
  onRefresh: () => Promise<unknown>;
  onClose: () => void;
}

export function SettingsDialog(props: Props) {
  const [tab, setTab] = useState<SettingsTab>(props.initialTab);
  return (
    <Dialog title="Settings" onClose={props.onClose} wide>
      <div className="flex min-h-0 flex-1 max-sm:flex-col">
        <div role="tablist" aria-label="Settings" aria-orientation="vertical" className="flex shrink-0 gap-px overflow-x-auto border-line p-2 max-sm:border-b sm:w-44 sm:flex-col sm:border-r">
          {TABS.map((t) => (
            <button
              key={t.key}
              role="tab"
              type="button"
              aria-selected={tab === t.key}
              onClick={() => setTab(t.key)}
              className={`shrink-0 rounded-md px-2.5 py-1.5 text-left text-[13px] ${tab === t.key ? "bg-charcoal font-medium text-ivory" : "text-parchment hover:bg-charcoal/60"}`}
            >
              {t.label}
            </button>
          ))}
        </div>
        <div className="min-w-0 flex-1 overflow-y-auto">
          {tab === "preferences" && <Preferences {...props} />}
          {tab === "knowledge" && <KnowledgePanel />}
          {tab === "brand" && <BrandPanel />}
          {tab === "permissions" && <PermissionsPanel />}
          {tab === "activity" && <ActivityPanel />}
          {tab === "system" && <SystemPanel {...props} />}
        </div>
      </div>
    </Dialog>
  );
}

function numberOrNull(value: string): number | null {
  return value.trim() === "" ? null : Number(value);
}

function Preferences({ settings, models, onSave }: Props) {
  const [form, setForm] = useState(() => ({
    defaultModel: settings?.default_model ? `${settings.default_provider ?? "ollama"}/${settings.default_model}` : "",
    systemPrompt: settings?.system_prompt ?? "",
    contextMax: String(settings?.context_max_messages ?? 60),
    temperature: settings?.temperature?.toString() ?? "",
    numCtx: settings?.num_ctx?.toString() ?? "",
    reasoning: settings?.reasoning ?? "auto",
  }));
  const [state, setState] = useState<{ saving: boolean; message: string | null; error: boolean }>({
    saving: false,
    message: null,
    error: false,
  });

  if (!settings) return <p className="px-5 py-6 text-sm text-muted">Settings are unavailable while the backend is unreachable.</p>;

  const update = (key: keyof typeof form) => (value: string) => setForm((f) => ({ ...f, [key]: value }));

  async function submit(event: FormEvent) {
    event.preventDefault();
    const chosen = models.find((m) => m.id === form.defaultModel);
    setState({ saving: true, message: null, error: false });
    try {
      await onSave({
        default_model: chosen?.name ?? null,
        default_provider: chosen?.provider ?? null,
        system_prompt: form.systemPrompt,
        context_max_messages: Number(form.contextMax),
        temperature: numberOrNull(form.temperature),
        num_ctx: numberOrNull(form.numCtx),
        reasoning: form.reasoning as Settings["reasoning"],
      });
      setState({ saving: false, message: "Saved.", error: false });
    } catch (error) {
      setState({ saving: false, message: error instanceof Error ? error.message : String(error), error: true });
    }
  }

  return (
    <form onSubmit={submit} className="space-y-5 px-5 py-5">
      <div>
        <label className="label" htmlFor="default-model">
          Default model
        </label>
        <select id="default-model" className="field" value={form.defaultModel} onChange={(e) => update("defaultModel")(e.target.value)}>
          <option value="">First available model</option>
          {models.map((m) => (
            <option key={m.id} value={m.id}>
              {m.name} ({m.provider_label})
            </option>
          ))}
        </select>
      </div>

      <div>
        <label className="label" htmlFor="reasoning">
          Reasoning before the answer
        </label>
        <select id="reasoning" className="field" value={form.reasoning} onChange={(e) => update("reasoning")(e.target.value)}>
          <option value="auto">Automatic: simple messages are answered straight away</option>
          <option value="always">Always, when the model can</option>
          <option value="never">Never</option>
        </select>
        <p className="mt-1 text-xs text-muted">Reasoning helps with hard questions and delays the first word.</p>
      </div>

      <div>
        <label className="label" htmlFor="system-prompt">
          System prompt
        </label>
        <textarea
          id="system-prompt"
          rows={5}
          maxLength={8000}
          className="field resize-y leading-relaxed"
          value={form.systemPrompt}
          onChange={(e) => update("systemPrompt")(e.target.value)}
        />
        <p className="mt-1 text-xs text-muted">Sent at the start of every conversation. Leave empty to send none.</p>
      </div>

      <fieldset>
        <legend className="mb-3 section-title">Context</legend>
        <div className="grid gap-4 sm:grid-cols-3">
          <NumberField
            id="context-max"
            label="History messages"
            hint="Most recent messages sent to the model (1–200)."
            value={form.contextMax}
            onChange={update("contextMax")}
            min={1}
            max={200}
            required
          />
          <NumberField
            id="num-ctx"
            label="Context window"
            hint="Tokens (Ollama num_ctx). Blank = model default."
            value={form.numCtx}
            onChange={update("numCtx")}
            min={512}
            max={262144}
            step={512}
          />
          <NumberField
            id="temperature"
            label="Temperature"
            hint="0–2. Blank = model default."
            value={form.temperature}
            onChange={update("temperature")}
            min={0}
            max={2}
            step={0.1}
          />
        </div>
      </fieldset>

      <div className="flex items-center justify-end gap-3 border-t border-line pt-4">
        {state.message && (
          <span role="status" className={`text-sm ${state.error ? "text-terracotta" : "text-olive"}`}>
            {state.message}
          </span>
        )}
        <button type="submit" className="btn-primary" disabled={state.saving}>
          {state.saving ? "Saving…" : "Save preferences"}
        </button>
      </div>
    </form>
  );
}

function NumberField(props: {
  id: string;
  label: string;
  hint: string;
  value: string;
  onChange: (v: string) => void;
  min: number;
  max: number;
  step?: number;
  required?: boolean;
}) {
  return (
    <div>
      <label className="label" htmlFor={props.id}>
        {props.label}
      </label>
      <input
        id={props.id}
        type="number"
        className="field"
        value={props.value}
        min={props.min}
        max={props.max}
        step={props.step ?? 1}
        required={props.required}
        onChange={(e) => props.onChange(e.target.value)}
      />
      <p className="mt-1 text-xs text-muted">{props.hint}</p>
    </div>
  );
}

function Indicator({ ok, warn }: { ok: boolean; warn?: boolean }) {
  return <span className={`inline-block h-2 w-2 rounded-full ${ok ? "bg-olive" : warn ? "bg-amber" : "bg-terracotta"}`} />;
}

function Section({ title, children }: { title: string; children: ReactNode }) {
  return (
    <section className="space-y-2">
      <h3 className="section-title">{title}</h3>
      <div className="rounded-md border border-line bg-obsidian/60 px-4 py-3 text-sm">{children}</div>
    </section>
  );
}

function Row({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className="flex flex-wrap justify-between gap-x-4 gap-y-0.5 py-1">
      <span className="text-muted">{label}</span>
      <span className="min-w-0 text-right break-all text-parchment">{children}</span>
    </div>
  );
}

function SystemPanel({ status, backendDown, models, modelsError, activeModel, onRefresh }: Props) {
  const [refreshing, setRefreshing] = useState(false);
  const storage = status?.storage;

  return (
    <div className="space-y-5 px-5 py-5">
      <div className="flex justify-end">
        <button
          type="button"
          className="btn-ghost"
          disabled={refreshing}
          onClick={async () => {
            setRefreshing(true);
            await onRefresh();
            setRefreshing(false);
          }}
        >
          <RefreshIcon size={14} /> {refreshing ? "Checking…" : "Refresh"}
        </button>
      </div>

      <Section title="Backend">
        <Row label="Connectivity">
          <span className="inline-flex items-center gap-2">
            <Indicator ok={!backendDown && !!status} />
            {backendDown ? "Unreachable" : status ? "Connected" : "Checking…"}
          </span>
        </Row>
        {status && (
          <>
            <Row label="Address">
              http://{status.backend.host}:{status.backend.port}
            </Row>
            <Row label="Version">{status.backend.version}</Row>
            <Row label="Uptime">{formatDuration(status.backend.uptime_seconds)}</Row>
          </>
        )}
      </Section>

      <Section title="Phone">
        <PhonePanel />
      </Section>

      <Section title="Providers">
        {!status && <p className="text-muted">Unavailable.</p>}
        {status?.providers.map((p) => (
          <div key={p.id} className="border-b border-line/60 py-2 last:border-0">
            <div className="flex items-center gap-2">
              <Indicator ok={p.reachable} />
              <span className="text-ivory">{p.label}</span>
              {p.id === status.default_provider && <span className="text-xs text-muted">default</span>}
              <span className={`ml-auto text-xs ${p.local ? "text-muted" : "text-amber"}`}>
                {p.local ? "local" : "external: data leaves this computer"}
              </span>
            </div>
            <Row label="Endpoint">{p.base_url}</Row>
            <Row label="Status">{p.reachable ? `Reachable, ${p.model_count} models` : "Unreachable"}</Row>
            {p.api_key_configured !== undefined && <Row label="API key">{p.api_key_configured ? "Configured" : "Not set"}</Row>}
            {p.detail && <p className="mt-1 text-xs text-terracotta">{p.detail}</p>}
          </div>
        ))}
        <p className="mt-2 text-xs text-muted">
          Providers are configured in the backend's <code className="font-mono">.env</code> file. See the README.
        </p>
      </Section>

      <Section title="Models">
        <Row label="Active model">{activeModel ? `${activeModel.name} (${activeModel.provider_label})` : "None selected"}</Row>
        <Row label="Available">{models.length}</Row>
        {modelsError && <p className="text-xs text-terracotta">{modelsError}</p>}
        {models.length > 0 && (
          <ul className="mt-2 grid gap-x-4 gap-y-1 font-mono text-xs text-parchment sm:grid-cols-2">
            {models.map((m) => (
              <li key={m.id} className="truncate" title={m.id}>
                {m.name}
              </li>
            ))}
          </ul>
        )}
      </Section>

      <Section title="Context configuration">
        {status ? (
          <>
            <Row label="History messages">{status.settings.context_max_messages}</Row>
            <Row label="Context window">{status.settings.num_ctx ?? "Model default"}</Row>
            <Row label="Temperature">{status.settings.temperature ?? "Model default"}</Row>
            <Row label="System prompt">{status.settings.system_prompt ? `${status.settings.system_prompt.length} characters` : "None"}</Row>
          </>
        ) : (
          <p className="text-muted">Unavailable.</p>
        )}
      </Section>

      <Section title="Image creation">
        {status?.images ? (
          <>
            <Row label="Status">
              <span className="inline-flex items-center gap-2">
                <Indicator ok={status.images.installed} warn />
                {status.images.installed
                  ? status.images.generating
                    ? "Creating an image…"
                    : status.images.loaded
                      ? "Ready (model loaded)"
                      : "Ready (loads on first use)"
                  : "No image model installed"}
              </span>
            </Row>
            <Row label="Creates images">{status.images.model}</Row>
            <Row label="Edits regions">{status.images.edit_model}</Row>
            <Row label="Device">{status.images.device}</Row>
            {status.images.last && (
              <Row label="Last image">
                {status.images.last.size}, {status.images.last.steps} steps, {status.images.last.seconds} s
              </Row>
            )}
          </>
        ) : (
          <p className="text-muted">Unavailable.</p>
        )}
      </Section>

      <Section title="Local storage">
        {storage?.status === "ok" ? (
          <>
            <Row label="Status">
              <span className="inline-flex items-center gap-2">
                <Indicator ok /> SQLite, schema v{storage.schema_version}
              </span>
            </Row>
            <Row label="Database">{storage.path}</Row>
            <Row label="Size">{formatBytes(storage.size_bytes)}</Row>
            <Row label="Conversations">{storage.conversations}</Row>
            <Row label="Messages">{storage.messages}</Row>
          </>
        ) : storage ? (
          <p className="text-terracotta">{storage.detail}</p>
        ) : (
          <p className="text-muted">Unavailable.</p>
        )}
      </Section>
    </div>
  );
}
