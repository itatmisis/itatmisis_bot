(function () {
  "use strict";

  var BOOT_TIMEOUT_MS = 15000;
  var RECOVERY_KEY = "itam-boot-recovery-v2";
  var hostScript = document.currentScript;
  var legacyHost = !(
    hostScript
    && typeof hostScript.getAttribute === "function"
    && hostScript.getAttribute("data-boot-protocol") === "2"
  );
  var startedAt = Date.now();
  var currentStage = "document";
  var terminal = false;
  var recoveryShown = false;
  var deadlineTimer = 0;
  var appVersion;
  var legacyRoot;
  var legacyInitialShell;
  var sent = Object.create(null);

  var events = {
    boot_started: true,
    telegram_sdk_ready: true,
    app_module_started: true,
    auth_started: true,
    auth_succeeded: true,
    boot_succeeded: true,
    boot_failed: true,
    recovery_shown: true
  };
  var stages = {
    document: true,
    telegram_sdk: true,
    module: true,
    react: true,
    auth: true,
    bootstrap: true,
    recovery: true
  };
  var outcomes = {
    started: true,
    ok: true,
    timeout: true,
    error: true,
    missing: true
  };

  function elapsedMs() {
    return Math.max(0, Math.min(120000, Date.now() - startedAt));
  }

  function createRequestId() {
    try {
      if (window.crypto && typeof window.crypto.randomUUID === "function") {
        return window.crypto.randomUUID();
      }
      if (window.crypto && typeof window.crypto.getRandomValues === "function") {
        var values = new Uint32Array(3);
        window.crypto.getRandomValues(values);
        return "boot-" + Array.prototype.map.call(values, function (value) {
          return value.toString(36);
        }).join("-");
      }
    } catch (_) {
      // Fall through to a non-identifying per-page random value.
    }
    return "boot-" + startedAt.toString(36) + "-" + Math.random().toString(36).slice(2, 12);
  }

  var clientRequestId = createRequestId().slice(0, 64);
  window.__ITAM_CLIENT_REQUEST_ID__ = clientRequestId;

  function telemetryUrl() {
    var script = hostScript;
    if (!script || !script.src) return "/api/v1/telemetry/boot";
    try {
      var pathname = new URL(script.src, window.location.href).pathname;
      var marker = "/app/boot-recovery.js";
      var markerIndex = pathname.lastIndexOf(marker);
      var prefix = markerIndex >= 0 ? pathname.slice(0, markerIndex) : "";
      return prefix + "/api/v1/telemetry/boot";
    } catch (_) {
      return "/api/v1/telemetry/boot";
    }
  }

  var TELEMETRY_URL = telemetryUrl();

  function report(eventName, stage, outcome) {
    if (!events[eventName] || !stages[stage] || !outcomes[outcome]) return;
    var dedupeKey = eventName + ":" + stage + ":" + outcome;
    if (sent[dedupeKey]) return;
    sent[dedupeKey] = true;

    var payload = {
      schema_version: 1,
      event: eventName,
      stage: stage,
      outcome: outcome,
      elapsed_ms: elapsedMs(),
      client_request_id: clientRequestId
    };
    if (appVersion) payload.app_version = appVersion;
    try {
      if (typeof window.fetch !== "function") return;
      window.fetch(TELEMETRY_URL, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
        credentials: "omit",
        referrerPolicy: "no-referrer",
        keepalive: true
      }).catch(function () { /* Boot must never depend on telemetry. */ });
    } catch (_) {
      // Boot must never depend on telemetry.
    }
  }

  function setStage(stage) {
    if (!terminal && stages[stage]) currentStage = stage;
  }

  function mark(eventName, stage, outcome) {
    if (terminal) return;
    setStage(stage);
    report(eventName, stage, outcome);
  }

  function setVersion(value) {
    if (typeof value === "string" && /^[A-Za-z0-9._-]{1,64}$/.test(value)) {
      appVersion = value;
    }
  }

  function removeRecovery() {
    var recovery = document.getElementById("itam-boot-recovery");
    if (recovery && recovery.parentNode) recovery.parentNode.removeChild(recovery);
  }

  function retry() {
    try {
      var attempts = Number(window.sessionStorage.getItem(RECOVERY_KEY) || "0");
      window.sessionStorage.setItem(RECOVERY_KEY, String(Math.min(9, attempts + 1)));
    } catch (_) {
      // Telegram privacy modes can disable sessionStorage.
    }
    var next = new URL(window.location.href);
    next.searchParams.set("_boot", Date.now().toString(36));
    window.location.replace(next.toString());
  }

  function renderRecovery(outcome) {
    if (terminal || recoveryShown) return;
    recoveryShown = true;
    report("boot_failed", currentStage, outcome);
    report("recovery_shown", "recovery", outcome);

    var render = function () {
      if (terminal || document.getElementById("itam-boot-recovery")) return;
      var recovery = document.createElement("section");
      recovery.id = "itam-boot-recovery";
      recovery.className = "boot-recovery";
      recovery.setAttribute("role", "alert");
      recovery.setAttribute("aria-live", "assertive");

      var icon = document.createElement("span");
      icon.className = "boot-recovery__icon";
      icon.setAttribute("aria-hidden", "true");
      icon.textContent = "!";
      var title = document.createElement("strong");
      title.textContent = "Не загрузилось";
      var message = document.createElement("span");
      message.textContent = "Проверь подключение и попробуй снова";
      var button = document.createElement("button");
      button.type = "button";
      button.textContent = "Повторить";
      button.addEventListener("click", retry, { once: true });

      recovery.appendChild(icon);
      recovery.appendChild(title);
      recovery.appendChild(message);
      recovery.appendChild(button);
      (document.body || document.documentElement).appendChild(recovery);
      button.focus();
    };

    if (document.body) render();
    else document.addEventListener("DOMContentLoaded", render, { once: true });
  }

  function complete(succeeded) {
    if (terminal) return;
    if (succeeded === true) report("boot_succeeded", "bootstrap", "ok");
    terminal = true;
    window.clearTimeout(deadlineTimer);
    removeRecovery();
    try { window.sessionStorage.removeItem(RECOVERY_KEY); } catch (_) { /* noop */ }
    window.removeEventListener("pageshow", checkDeadline);
    window.removeEventListener("focus", checkDeadline);
    window.removeEventListener("online", checkDeadline);
    document.removeEventListener("DOMContentLoaded", captureLegacyShell);
    document.removeEventListener("visibilitychange", checkWhenVisible);
  }

  function captureLegacyShell() {
    if (!legacyHost || terminal) return;
    var root = document.getElementById("root");
    if (!root) return;
    var child = root.firstElementChild;
    legacyRoot = root;
    if (child && (
      (" " + child.className + " ").indexOf(" boot-shell ") >= 0
      || legacyElementIsLoading(child)
    )) {
      legacyInitialShell = child;
    } else if (child) {
      complete();
    }
  }

  function legacyElementIsLoading(element) {
    if (!element) return false;
    var classes = " " + element.className + " ";
    var ariaBusy = typeof element.getAttribute === "function"
      ? element.getAttribute("aria-busy")
      : null;
    return classes.indexOf(" state-screen--loading ") >= 0 || ariaBusy === "true";
  }

  function legacyUiHasTakenOver() {
    if (!legacyHost || !legacyRoot) return false;
    var current = legacyRoot.firstElementChild;
    if (!current || current === legacyInitialShell) return false;
    return !legacyElementIsLoading(current);
  }

  function checkDeadline() {
    if (terminal || Date.now() - startedAt < BOOT_TIMEOUT_MS) return;
    // A previous release does not know about complete(). Detect its React
    // takeover by identity of the original static shell before showing a new
    // watchdog overlay over an already-working legacy UI.
    if (legacyUiHasTakenOver()) {
      complete();
      return;
    }
    renderRecovery("timeout");
  }

  function checkWhenVisible() {
    if (document.visibilityState !== "hidden") checkDeadline();
  }

  window.__ITAM_BOOT__ = {
    mark: mark,
    stage: setStage,
    setVersion: setVersion,
    complete: complete,
    recover: function (stage, outcome) {
      if (terminal) return;
      setStage(stage);
      renderRecovery(outcome);
    },
    retry: retry
  };

  report("boot_started", "document", "started");
  deadlineTimer = window.setTimeout(checkDeadline, BOOT_TIMEOUT_MS);
  window.addEventListener("pageshow", checkDeadline);
  window.addEventListener("focus", checkDeadline);
  window.addEventListener("online", checkDeadline);
  document.addEventListener("visibilitychange", checkWhenVisible);
  if (legacyHost) {
    if (document.readyState === "loading") {
      document.addEventListener("DOMContentLoaded", captureLegacyShell, { once: true });
    } else {
      captureLegacyShell();
    }
  }
})();
