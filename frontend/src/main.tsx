import { Component, StrictMode, type ErrorInfo, type ReactNode } from "react";
import { createRoot } from "react-dom/client";
import { QueryClientProvider } from "@tanstack/react-query";

import App from "./App";
import { appQueryClient } from "./queryClient";
import { completeBoot, isBootCompleted, markBoot, recoverBoot, retryBoot, setBootVersion, stageBoot } from "./boot";
import "./styles.css";
import "./deslop.css";
import "./safe-area.css";

setBootVersion(import.meta.env.VITE_APP_VERSION || "unknown");
markBoot("app_module_started", "module", "started");
stageBoot("react");

function syncVisualViewportLayout() {
  const visualWidth = window.visualViewport?.width;
  const effectiveWidth = Math.max(
    240,
    Math.round(Math.min(
      window.innerWidth,
      document.documentElement.clientWidth || window.innerWidth,
      visualWidth && visualWidth > 0 ? visualWidth : window.innerWidth
    ))
  );
  const root = document.documentElement;
  root.style.setProperty("--app-visual-viewport-width", `${effectiveWidth}px`);
  root.classList.toggle("layout-compact", effectiveWidth <= 900);
  root.classList.toggle("layout-compact-narrow", effectiveWidth <= 620);
}

syncVisualViewportLayout();
window.addEventListener("resize", syncVisualViewportLayout, { passive: true });
window.visualViewport?.addEventListener("resize", syncVisualViewportLayout, { passive: true });

class RootErrorBoundary extends Component<{ children: ReactNode }, { failed: boolean }> {
  state = { failed: false };

  static getDerivedStateFromError() {
    return { failed: true };
  }

  componentDidCatch(error: Error, info: ErrorInfo) {
    console.error("Mini App render failed", error, info.componentStack);
    markBoot("boot_failed", "react", "error");
    completeBoot();
  }

  render() {
    if (this.state.failed) {
      return <main className="boot-shell" data-failed="true" role="alert">
        <img alt="IT at MISIS" src={`${import.meta.env.BASE_URL}itam.svg`} />
        <strong>Не загрузилось</strong>
        <span>Проверь подключение и попробуй снова</span>
        <button type="button" onClick={retryBoot}>Повторить</button>
      </main>;
    }
    return this.props.children;
  }
}

window.addEventListener("vite:preloadError", (event) => {
  if (!isBootCompleted()) {
    event.preventDefault();
    recoverBoot("module", "error");
  }
});

function renderApp(): void {
  createRoot(document.getElementById("root")!).render(
    <StrictMode>
      <RootErrorBoundary>
        <QueryClientProvider client={appQueryClient}>
          <App />
        </QueryClientProvider>
      </RootErrorBoundary>
    </StrictMode>
  );
}

const query = new URLSearchParams(window.location.search);
const needsTelegram = !query.has("attendance_display")
  && query.get("cms") !== "1"
  && !import.meta.env.VITE_DEV_INIT_DATA;
const telegramReady = window.__ITAM_TELEGRAM_READY__;
if (needsTelegram && telegramReady) {
  void telegramReady.then(renderApp, renderApp);
} else {
  renderApp();
}

if ("serviceWorker" in navigator) {
  window.addEventListener("load", () => {
    const cleanupKey = "itam-service-worker-cleanup-20260826";
    try {
      if (localStorage.getItem(cleanupKey) === "done") return;
    } catch {
      // Telegram privacy modes can disable localStorage; cleanup still runs.
    }
    const appPath = new URL(import.meta.env.BASE_URL, window.location.origin).pathname;
    const unregister = navigator.serviceWorker.getRegistrations().then((registrations) =>
      Promise.all(
        registrations
          .filter((registration) => new URL(registration.scope).pathname.startsWith(appPath))
          .map((registration) => registration.unregister())
      )
    );
    const clearCaches = "caches" in window
      ? caches.keys().then((keys) =>
        Promise.all(
          keys
            .filter((key) => key.startsWith("itam-community-shell-"))
            .map((key) => caches.delete(key))
        ))
      : Promise.resolve([]);
    void Promise.all([unregister, clearCaches]).then(() => {
      try { localStorage.setItem(cleanupKey, "done"); } catch { /* noop */ }
    });
  });
}
