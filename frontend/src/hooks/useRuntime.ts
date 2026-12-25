import { useCallback, useEffect, useState } from "react";
import { api } from "../api/client";
import type { Runtime } from "../api/types";

const IDLE_MS = 6000;
const WORKING_MS = 2500;

/** What the computer is doing for The Logos: models in memory, free memory, departments at work,
    things waiting for the user. Polled only while the window is visible. */
export function useRuntime(busy: boolean) {
  const [runtime, setRuntime] = useState<Runtime | null>(null);
  const refresh = useCallback(async () => {
    try {
      setRuntime(await api.runtime());
    } catch {
      setRuntime(null); // unknown is shown as unknown, not as the last known state
    }
  }, []);
  const working = busy || (runtime?.working.length ?? 0) > 0;
  useEffect(() => {
    const tick = () => {
      if (!document.hidden) void refresh();
    };
    tick();
    const timer = window.setInterval(tick, working ? WORKING_MS : IDLE_MS);
    document.addEventListener("visibilitychange", tick);
    return () => {
      window.clearInterval(timer);
      document.removeEventListener("visibilitychange", tick);
    };
  }, [refresh, working]);
  return { runtime, refresh };
}
