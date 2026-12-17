import type { QrChallenge } from "./types";

export interface QrClock {
  now(): number;
  setTimeout(callback: () => void, delay: number): number;
  clearTimeout(id: number): void;
}

const browserClock: QrClock = {
  now: () => Date.now(),
  setTimeout: (callback, delay) => window.setTimeout(callback, delay),
  clearTimeout: (id) => window.clearTimeout(id),
};

/** Polling and expiry are independent: an unavailable server cannot leave a stale QR visible. */
export function startQrPolling<T>(options: {
  load: (signal: AbortSignal) => Promise<T>;
  challenge: (value: T) => QrChallenge | null | undefined;
  update: (value: T | undefined, valid: boolean) => void;
  error: (error: unknown | undefined) => void;
  clock?: QrClock;
}) {
  const clock = options.clock || browserClock;
  let stopped = false;
  let pending = false;
  let pollTimer = 0;
  let expiryTimer = 0;
  let timeoutTimer = 0;
  let controller: AbortController | undefined;
  let value: T | undefined;
  let validUntil = 0;
  let failures = 0;

  const expire = () => {
    if (!stopped && value !== undefined && clock.now() >= validUntil) {
      options.update(value, false);
    }
  };
  const schedule = (delay: number) => {
    clock.clearTimeout(pollTimer);
    if (!stopped) pollTimer = clock.setTimeout(() => void refresh(), delay);
  };
  const refresh = async () => {
    expire();
    if (stopped || pending) return;
    clock.clearTimeout(pollTimer);
    pending = true;
    controller = new AbortController();
    const signal = controller.signal;
    const started = clock.now();
    try {
      const timeout = new Promise<never>((_, reject) => {
        timeoutTimer = clock.setTimeout(() => {
          controller?.abort();
          reject(new Error("qr_refresh_timeout"));
        }, 6000);
      });
      const next = await Promise.race([options.load(signal), timeout]);
      if (stopped) return;
      value = next;
      failures = 0;
      const challenge = options.challenge(next);
      const received = clock.now();
      // issued_at avoids dependence on a wrongly configured phone/projector clock.
      const lifetime = challenge
        ? Date.parse(challenge.expires_at) - (challenge.issued_at ? Date.parse(challenge.issued_at) : received)
          - (challenge.issued_at ? received - started : 0)
        : 0;
      const remaining = Number.isFinite(lifetime) ? Math.max(0, lifetime) : 0;
      validUntil = received + remaining;
      clock.clearTimeout(expiryTimer);
      options.update(next, Boolean(challenge) && remaining > 0);
      options.error(undefined);
      if (challenge && remaining > 0) expiryTimer = clock.setTimeout(expire, remaining + 1);
      const delay = challenge
        ? Math.max(1000, Math.min(10000, challenge.refresh_after_seconds * 1000, remaining / 3))
        : 3000;
      schedule(delay);
    } catch (error) {
      if (stopped) return;
      options.error(error);
      const status = (error as { status?: number } | null)?.status;
      if (status === 401 || status === 403 || status === 404) {
        value = undefined;
        validUntil = 0;
        clock.clearTimeout(expiryTimer);
        options.update(undefined, false);
      } else {
        expire();
        schedule(Math.min(10000, 2000 * 2 ** Math.min(failures++, 3)));
      }
    } finally {
      clock.clearTimeout(timeoutTimer);
      pending = false;
    }
  };
  void refresh();
  return {
    refresh,
    stop() {
      stopped = true;
      clock.clearTimeout(pollTimer);
      clock.clearTimeout(expiryTimer);
      clock.clearTimeout(timeoutTimer);
      controller?.abort();
    },
  };
}
