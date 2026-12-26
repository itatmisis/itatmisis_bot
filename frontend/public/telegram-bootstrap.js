(function () {
  "use strict";

  var SDK_TIMEOUT_MS = 7000;
  var boot = window.__ITAM_BOOT__;
  var settled = false;
  var timer = 0;
  var resolveReady;

  window.__ITAM_TELEGRAM_READY__ = new Promise(function (resolve) {
    resolveReady = resolve;
  });

  function prepareWebApp() {
    var telegram = window.Telegram;
    var webApp = telegram && telegram.WebApp;
    if (!webApp) return undefined;
    try {
      webApp.ready();
      webApp.expand();
    } catch (_) {
      // App.tsx will still provide an actionable terminal state.
    }
    window.__ITAM_BOOT_TIMINGS__ = Object.assign(
      {},
      window.__ITAM_BOOT_TIMINGS__,
      { readyAt: performance.now() }
    );
    return webApp;
  }

  function finish(outcome, preparedWebApp) {
    if (settled) return;
    var webApp = preparedWebApp || prepareWebApp();
    settled = true;
    window.clearTimeout(timer);
    if (webApp) {
      if (boot) boot.mark("telegram_sdk_ready", "telegram_sdk", "ok");
    } else if (boot) {
      boot.mark("boot_failed", "telegram_sdk", outcome);
    }
    // From this point the external SDK can no longer block startup. If the
    // page still does not reach the Vite entrypoint, attribute the watchdog
    // timeout to module loading rather than to Telegram.
    if (boot) boot.stage("module");
    resolveReady(webApp);
  }

  if (boot) boot.stage("telegram_sdk");
  var existingWebApp = prepareWebApp();
  if (existingWebApp) {
    finish("ok", existingWebApp);
    return;
  }

  function localSdkUrl() {
    var current = document.currentScript;
    if (current && current.src) {
      try {
        var resolved = new URL("telegram-web-app.js?63", current.src);
        return resolved.pathname + resolved.search;
      } catch (_) {
        // Fall through to relative path.
      }
    }
    return "./telegram-web-app.js?63";
  }

  var script = document.createElement("script");
  script.src = localSdkUrl();
  script.async = true;
  script.referrerPolicy = "no-referrer";
  script.addEventListener("load", function () { finish("missing"); }, { once: true });
  script.addEventListener("error", function () { finish("error"); }, { once: true });
  timer = window.setTimeout(function () { finish("timeout"); }, SDK_TIMEOUT_MS);
  document.head.appendChild(script);
})();
