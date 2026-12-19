import { useEffect, useState } from "react";
import { ApiError, errorMessage, request } from "./api";

/** Schedule after completion; cancelled requests never publish stale snapshots. */
export function useAdminData<T>(path: string, interval = 0, keepPolling?: (data: T) => boolean, paused = false) {
  const [snapshot, setSnapshot] = useState<{ data: T; receivedAt: number; startedAt: number } | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [revision, setRevision] = useState(0);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    if (paused) return;
    let active = true;
    let timer: ReturnType<typeof setTimeout> | undefined;
    const controller = new AbortController();
    let wantsMore = interval > 0;
    let inFlight = false;
    async function load() {
      const startedAt = Date.now();
      let again = interval > 0;
      inFlight = true;
      try {
        const data = await request<T>(path, { signal: controller.signal });
        if (!active) return;
        setSnapshot({ data, receivedAt: Date.now(), startedAt });
        setError(null);
        again = again && (!keepPolling || keepPolling(data));
      } catch (reason) {
        if (!active) return;
        setError(errorMessage(reason));
        // A request the server will never accept (bad id, gone, signed out) is not retried.
        if (reason instanceof ApiError && reason.status >= 400 && reason.status < 500 && reason.status !== 429) again = false;
      } finally {
        inFlight = false;
        if (active) {
          setLoading(false);
          wantsMore = again;
          // A hidden tab stops polling; coming back refreshes at once.
          if (again && document.visibilityState !== "hidden") timer = setTimeout(() => void load(), interval);
        }
      }
    }
    function onVisibility() {
      clearTimeout(timer);
      timer = undefined;
      if (document.visibilityState !== "hidden" && wantsMore && !inFlight) void load();
    }
    document.addEventListener("visibilitychange", onVisibility);
    setLoading(true);
    void load();
    return () => {
      active = false;
      controller.abort();
      clearTimeout(timer);
      document.removeEventListener("visibilitychange", onVisibility);
    };
  }, [path, interval, keepPolling, paused, revision]);

  return {
    snapshot,
    error,
    loading,
    refresh: () => setRevision(value => value + 1),
    update: (updater: (current: T) => T) => setSnapshot(current => current ? { ...current, data: updater(current.data) } : current),
  };
}
