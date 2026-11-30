import { useCallback, useEffect, useState } from "react";
import { api, ApiError } from "../api/client";
import type { ModelInfo, Settings, SystemStatus } from "../api/types";

const STATUS_POLL_MS = 30_000;

/** Backend status, available models and settings, kept fresh. */
export function useSystem() {
  const [status, setStatus] = useState<SystemStatus | null>(null);
  const [backendDown, setBackendDown] = useState(false);
  const [models, setModels] = useState<ModelInfo[]>([]);
  const [modelsLoading, setModelsLoading] = useState(true);
  const [modelsError, setModelsError] = useState<string | null>(null);
  const [settings, setSettings] = useState<Settings | null>(null);

  const refreshStatus = useCallback(async () => {
    try {
      setStatus(await api.status());
      setBackendDown(false);
    } catch (error) {
      if (error instanceof ApiError && error.status === 0) setBackendDown(true);
    }
  }, []);

  const refreshModels = useCallback(async () => {
    setModelsLoading(true);
    try {
      const response = await api.models();
      setModels(response.models);
      setModelsError(response.errors.length ? response.errors.map((e) => e.detail).join("; ") : null);
    } catch (error) {
      setModels([]);
      setModelsError(error instanceof Error ? error.message : String(error));
    } finally {
      setModelsLoading(false);
    }
  }, []);

  const refreshSettings = useCallback(async () => {
    try {
      setSettings(await api.settings());
    } catch {
      // Status polling reports connectivity problems.
    }
  }, []);

  const refreshAll = useCallback(
    () => Promise.all([refreshStatus(), refreshModels(), refreshSettings()]),
    [refreshStatus, refreshModels, refreshSettings],
  );

  const saveSettings = useCallback(async (changes: Partial<Settings>) => {
    const saved = await api.updateSettings(changes);
    setSettings(saved);
    return saved;
  }, []);

  useEffect(() => {
    void refreshAll();
    const timer = window.setInterval(refreshStatus, STATUS_POLL_MS);
    const onFocus = () => void refreshStatus();
    window.addEventListener("focus", onFocus);
    return () => {
      window.clearInterval(timer);
      window.removeEventListener("focus", onFocus);
    };
  }, [refreshAll, refreshStatus]);

  // When the provider comes back (or goes away), refresh the model list.
  const providersReachable = status?.providers.map((p) => p.reachable).join(",");
  useEffect(() => {
    if (providersReachable !== undefined) void refreshModels();
  }, [providersReachable, refreshModels]);

  return {
    status,
    backendDown,
    models,
    modelsLoading,
    modelsError,
    settings,
    refreshAll,
    refreshStatus,
    saveSettings,
  };
}
