import type { TelegramWebApp } from "./telegram";
import { onCLS, onINP, onLCP, type Metric } from "web-vitals";

type NavigationWithTransfer = PerformanceNavigationTiming & {
  decodedBodySize: number;
  transferSize: number;
};

let latestLcp = 0;
let performanceReported = false;
let webVitalsStarted = false;

window.__ITAM_BOOT_TIMINGS__ = {
  ...window.__ITAM_BOOT_TIMINGS__,
  appStartedAt: performance.now()
};

if (
  "PerformanceObserver" in window &&
  PerformanceObserver.supportedEntryTypes?.includes("largest-contentful-paint")
) {
  try {
    const observer = new PerformanceObserver((list) => {
      const entry = list.getEntries().at(-1);
      if (entry) latestLcp = entry.startTime;
    });
    observer.observe({ type: "largest-contentful-paint", buffered: true });
  } catch {
    // Older Telegram WebViews may expose PerformanceObserver without LCP support.
  }
}

export function runWhenIdle(callback: () => void, timeout = 2_500): void {
  const requestIdle = window.requestIdleCallback;
  if (typeof requestIdle === "function") {
    requestIdle(callback, { timeout });
    return;
  }
  setTimeout(callback, Math.min(timeout, 800));
}

export function collectPerformanceProperties(
  webApp: TelegramWebApp | undefined,
  authDurationMs: number,
  contentReadyMs: number
): Record<string, boolean | number | string> | undefined {
  if (performanceReported) return undefined;
  performanceReported = true;

  const navigation = performance.getEntriesByType("navigation")[0] as
    | NavigationWithTransfer
    | undefined;
  const fcp = performance.getEntriesByName("first-contentful-paint")[0];
  const connection = (
    navigator as Navigator & { connection?: { effectiveType?: string } }
  ).connection;
  const readyAt = window.__ITAM_BOOT_TIMINGS__?.readyAt;
  const properties: Record<string, boolean | number | string> = {
    auth_ms: Math.round(authDurationMs),
    content_ready_ms: Math.round(contentReadyMs)
  };

  if (readyAt !== undefined) properties.ready_ms = Math.round(readyAt);
  if (fcp) properties.fcp_ms = Math.round(fcp.startTime);
  if (latestLcp) properties.lcp_ms = Math.round(latestLcp);
  if (navigation) {
    properties.ttfb_ms = Math.round(navigation.responseStart);
    properties.transfer_kb = Math.round(navigation.transferSize / 1024);
    properties.cached =
      navigation.transferSize === 0 && navigation.decodedBodySize > 0;
  }
  if (connection?.effectiveType) {
    properties.connection_type = connection.effectiveType.toLowerCase();
  }
  if (webApp?.platform) properties.platform = webApp.platform.toLowerCase();
  if (webApp?.version) properties.version = webApp.version.toLowerCase();

  return properties;
}

export function startWebVitalsReporting(
  report: (properties: Record<string, number | string>) => void
): void {
  if (webVitalsStarted) return;
  webVitalsStarted = true;
  const handler = (metric: Metric) => {
    report({
      metric_name: metric.name.toLowerCase(),
      metric_value: Math.round(metric.value * 10) / 10,
      metric_rating: metric.rating,
      navigation_type: metric.navigationType
    });
  };
  onCLS(handler);
  onINP(handler);
  onLCP(handler);
}
