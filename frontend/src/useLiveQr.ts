import { useCallback, useEffect, useState } from "react";
import { startQrPolling } from "./qrRefresh";
import type { QrChallenge } from "./types";

export function useLiveQr<T>(key: string | undefined, load: (signal: AbortSignal) => Promise<T>, challenge: (value: T) => QrChallenge | null | undefined) {
  const [state, setState] = useState<{ key?: string; value?: T; valid: boolean; error?: unknown }>({ valid: false });
  const [attempt, setAttempt] = useState(0);
  const retry = useCallback(() => setAttempt((value) => value + 1), []);
  useEffect(() => {
    setState({ key, valid: false });
    if (!key) return;
    const poller = startQrPolling({
      load, challenge,
      update: (value, valid) => setState((current) => ({ ...current, key, value, valid })),
      error: (error) => setState((current) => ({ ...current, key, error })),
    });
    const resume = () => { if (document.visibilityState !== "hidden") void poller.refresh(); };
    window.addEventListener("online", resume);
    window.addEventListener("focus", resume);
    document.addEventListener("visibilitychange", resume);
    return () => {
      poller.stop();
      window.removeEventListener("online", resume);
      window.removeEventListener("focus", resume);
      document.removeEventListener("visibilitychange", resume);
    };
  }, [key, load, challenge, attempt]);
  return { ...(state.key === key ? state : { valid: false, value: undefined, error: undefined }), retry };
}
