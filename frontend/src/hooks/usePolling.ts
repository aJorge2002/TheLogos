import { useCallback, useEffect, useState } from "react";
import { errorText } from "../lib/format";

/** Repeats ``load`` every ``ms`` while mounted and visible. Keeps the last data if a refresh fails. */
export function usePolling<T>(load: () => Promise<T>, ms: number): { data: T | null; error: string | null; refresh: () => Promise<void> } {
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState<string | null>(null);
  const refresh = useCallback(async () => {
    try {
      setData(await load());
      setError(null);
    } catch (e) {
      setError(errorText(e));
    }
  }, [load]);
  useEffect(() => {
    void refresh();
    const timer = window.setInterval(() => {
      if (!document.hidden) void refresh();
    }, ms);
    return () => window.clearInterval(timer);
  }, [refresh, ms]);
  return { data, error, refresh };
}
