import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import test from "node:test";
import vm from "node:vm";

const bootSource = await readFile(new URL("../public/boot-recovery.js", import.meta.url), "utf8");
const telegramSource = await readFile(new URL("../public/telegram-bootstrap.js", import.meta.url), "utf8");
const indexSource = await readFile(new URL("../index.html", import.meta.url), "utf8");

class FakeTarget {
  listeners = new Map();

  addEventListener(type, listener, options = {}) {
    const listeners = this.listeners.get(type) || [];
    listeners.push({ listener, once: Boolean(options?.once) });
    this.listeners.set(type, listeners);
  }

  removeEventListener(type, listener) {
    this.listeners.set(type, (this.listeners.get(type) || []).filter((entry) => entry.listener !== listener));
  }

  dispatch(type) {
    const entries = [...(this.listeners.get(type) || [])];
    for (const entry of entries) {
      entry.listener({ type });
      if (entry.once) this.removeEventListener(type, entry.listener);
    }
  }
}

class FakeElement extends FakeTarget {
  children = [];
  attributes = new Map();
  parentNode;
  id = "";
  className = "";
  textContent = "";
  type = "";

  constructor(tagName, state) {
    super();
    this.tagName = tagName.toUpperCase();
    this.state = state;
  }

  setAttribute(name, value) {
    this.attributes.set(name, String(value));
  }

  getAttribute(name) {
    return this.attributes.get(name) ?? null;
  }

  appendChild(child) {
    child.parentNode = this;
    this.children.push(child);
    if (this === this.state.document.head && child.tagName === "SCRIPT") this.state.loadedScript = child;
    return child;
  }

  removeChild(child) {
    this.children = this.children.filter((item) => item !== child);
    child.parentNode = undefined;
  }

  focus() {
    this.state.focused = this;
  }

  get firstElementChild() {
    return this.children[0] || null;
  }
}

function createRuntime({ legacyHost = false } = {}) {
  const state = {
    now: 1_700_000_000_000,
    fetches: [],
    timers: new Map(),
    nextTimer: 1,
    storage: new Map(),
    replacements: [],
    focused: undefined,
    loadedScript: undefined
  };
  const document = new FakeTarget();
  state.document = document;
  document.readyState = "complete";
  document.visibilityState = "visible";
  document.currentScript = {
    src: "https://example.test/community/app/boot-recovery.js",
    getAttribute: (name) => name === "data-boot-protocol" && !legacyHost ? "2" : null
  };
  document.createElement = (tagName) => new FakeElement(tagName, state);
  document.documentElement = new FakeElement("html", state);
  document.head = new FakeElement("head", state);
  document.body = new FakeElement("body", state);
  document.documentElement.appendChild(document.head);
  document.documentElement.appendChild(document.body);
  document.getElementById = (id) => {
    const find = (element) => {
      if (element.id === id) return element;
      for (const child of element.children) {
        const match = find(child);
        if (match) return match;
      }
      return undefined;
    };
    return find(document.documentElement) || null;
  };

  const window = new FakeTarget();
  window.document = document;
  window.crypto = { randomUUID: () => "11111111-2222-4333-8444-555555555555" };
  window.fetch = (url, options) => {
    state.fetches.push({ url, options, payload: JSON.parse(options.body) });
    return Promise.resolve({ ok: true });
  };
  window.setTimeout = (callback, delay) => {
    const id = state.nextTimer++;
    state.timers.set(id, { callback, due: state.now + delay });
    return id;
  };
  window.clearTimeout = (id) => state.timers.delete(id);
  window.sessionStorage = {
    getItem: (key) => state.storage.get(key) ?? null,
    setItem: (key, value) => state.storage.set(key, String(value)),
    removeItem: (key) => state.storage.delete(key)
  };
  window.location = {
    href: "https://example.test/app/?event=7",
    replace: (value) => state.replacements.push(value)
  };

  class FakeDate extends Date {
    static now() { return state.now; }
  }

  const context = vm.createContext({
    Array,
    Date: FakeDate,
    JSON,
    Math,
    Object,
    Promise,
    Uint32Array,
    URL,
    document,
    performance: { now: () => state.now - 1_700_000_000_000 },
    window
  });

  state.advanceTo = (now) => {
    state.now = now;
    const due = [...state.timers.entries()].filter(([, timer]) => timer.due <= now);
    for (const [id, timer] of due) {
      state.timers.delete(id);
      timer.callback();
    }
  };
  return { context, document, state, window };
}

test("watchdog precedes the deferred self-hosted SDK bridge during rollout", () => {
  const watchdogAt = indexSource.indexOf("boot-recovery.js");
  const sdkAt = indexSource.indexOf("%BASE_URL%telegram-web-app.js?63");
  const bootstrapAt = indexSource.indexOf("telegram-bootstrap.js");

  assert.ok(watchdogAt >= 0 && watchdogAt < sdkAt && sdkAt < bootstrapAt);
  assert.ok(!indexSource.includes("https://telegram.org/js/telegram-web-app.js"));
  assert.match(indexSource, /<meta name="referrer" content="no-referrer" \/>/);
  assert.match(indexSource, /data-boot-protocol="2" src="%BASE_URL%boot-recovery\.js"/);
  assert.match(indexSource, /<script defer vite-ignore src="%BASE_URL%telegram-web-app\.js\?63"><\/script>/);
  assert.match(indexSource, /<script defer vite-ignore src="%BASE_URL%telegram-bootstrap\.js"><\/script>/);
});

test("watchdog starts before app code and recovers after a frozen WebView resumes", () => {
  const runtime = createRuntime();
  vm.runInContext(bootSource, runtime.context);

  assert.equal(runtime.state.fetches[0].payload.event, "boot_started");
  assert.equal(runtime.state.fetches[0].url, "/community/api/v1/telemetry/boot");
  assert.deepEqual(Object.keys(runtime.state.fetches[0].payload).sort(), [
    "client_request_id", "elapsed_ms", "event", "outcome", "schema_version", "stage"
  ]);

  runtime.window.__ITAM_BOOT__.stage("auth");
  runtime.state.now += 20_000;
  runtime.window.dispatch("pageshow");

  assert.ok(runtime.document.getElementById("itam-boot-recovery"));
  assert.deepEqual(runtime.state.fetches.map((entry) => entry.payload.event), [
    "boot_started", "boot_failed", "recovery_shown"
  ]);
  assert.equal(runtime.state.fetches[1].payload.stage, "auth");
  assert.equal(runtime.state.fetches[1].payload.outcome, "timeout");
  assert.equal(runtime.state.fetches[1].payload.elapsed_ms, 20_000);
});

test("terminal UI disarms recovery and clears the retry marker", () => {
  const runtime = createRuntime();
  runtime.state.storage.set("itam-boot-recovery-v2", "1");
  vm.runInContext(bootSource, runtime.context);

  runtime.window.__ITAM_BOOT__.complete();
  runtime.state.now += 20_000;
  runtime.window.dispatch("pageshow");

  assert.equal(runtime.document.getElementById("itam-boot-recovery"), null);
  assert.equal(runtime.state.storage.has("itam-boot-recovery-v2"), false);
});

test("successful terminal UI reports total boot duration before disarming", () => {
  const runtime = createRuntime();
  vm.runInContext(bootSource, runtime.context);
  runtime.state.now += 1_250;

  runtime.window.__ITAM_BOOT__.complete(true);

  const success = runtime.state.fetches.find((entry) =>
    entry.payload.event === "boot_succeeded"
  );
  assert.equal(success.payload.stage, "bootstrap");
  assert.equal(success.payload.outcome, "ok");
  assert.equal(success.payload.elapsed_ms, 1_250);
});

test("terminal boot ignores later runtime refresh failures", () => {
  const runtime = createRuntime();
  vm.runInContext(bootSource, runtime.context);
  runtime.window.__ITAM_BOOT__.complete(true);
  const sentAtCompletion = runtime.state.fetches.length;

  runtime.window.__ITAM_BOOT__.mark("boot_failed", "bootstrap", "error");
  runtime.window.__ITAM_BOOT__.recover("bootstrap", "error");

  assert.equal(runtime.state.fetches.length, sentAtCompletion);
  assert.equal(runtime.document.getElementById("itam-boot-recovery"), null);
});

test("new watchdog recognizes takeover by a legacy app without complete hook", () => {
  const runtime = createRuntime({ legacyHost: true });
  const root = new FakeElement("div", runtime.state);
  root.id = "root";
  const initialShell = new FakeElement("main", runtime.state);
  initialShell.className = "boot-shell";
  root.appendChild(initialShell);
  runtime.document.body.appendChild(root);
  vm.runInContext(bootSource, runtime.context);

  root.removeChild(initialShell);
  const legacyApp = new FakeElement("main", runtime.state);
  legacyApp.className = "state-screen";
  root.appendChild(legacyApp);
  runtime.state.advanceTo(runtime.state.now + 15_000);

  assert.equal(runtime.document.getElementById("itam-boot-recovery"), null);
  assert.deepEqual(runtime.state.fetches.map((entry) => entry.payload.event), [
    "boot_started"
  ]);
});

test("new watchdog still recovers a legacy app stuck on its auth loader", () => {
  const runtime = createRuntime({ legacyHost: true });
  const root = new FakeElement("div", runtime.state);
  root.id = "root";
  const initialShell = new FakeElement("main", runtime.state);
  initialShell.className = "boot-shell";
  initialShell.setAttribute("aria-busy", "true");
  root.appendChild(initialShell);
  runtime.document.body.appendChild(root);
  vm.runInContext(bootSource, runtime.context);

  root.removeChild(initialShell);
  const legacyLoader = new FakeElement("main", runtime.state);
  legacyLoader.className = "state-screen state-screen--loading";
  root.appendChild(legacyLoader);
  runtime.state.advanceTo(runtime.state.now + 15_000);

  assert.ok(runtime.document.getElementById("itam-boot-recovery"));
  assert.deepEqual(runtime.state.fetches.map((entry) => entry.payload.event), [
    "boot_started", "boot_failed", "recovery_shown"
  ]);
});

test("manual retry preserves the deep link and cache-busts the next boot", () => {
  const runtime = createRuntime();
  vm.runInContext(bootSource, runtime.context);

  runtime.window.__ITAM_BOOT__.retry();

  assert.equal(runtime.state.storage.get("itam-boot-recovery-v2"), "1");
  const replacement = new URL(runtime.state.replacements[0]);
  assert.equal(replacement.searchParams.get("event"), "7");
  assert.ok(replacement.searchParams.get("_boot"));
});

test("release version is attached only after safe module metadata is available", () => {
  const runtime = createRuntime();
  vm.runInContext(bootSource, runtime.context);

  runtime.window.__ITAM_BOOT__.setVersion("abc1234");
  runtime.window.__ITAM_BOOT__.mark("app_module_started", "module", "started");

  assert.equal(runtime.state.fetches[0].payload.app_version, undefined);
  assert.equal(runtime.state.fetches[1].payload.app_version, "abc1234");
});

test("Telegram SDK is loaded asynchronously and resolves the shared readiness promise", async () => {
  const runtime = createRuntime();
  vm.runInContext(bootSource, runtime.context);
  vm.runInContext(telegramSource, runtime.context);

  assert.equal(runtime.state.loadedScript.src, "/community/app/telegram-web-app.js?63");
  assert.equal(runtime.state.loadedScript.async, true);
  let readyCalls = 0;
  let expandCalls = 0;
  runtime.window.Telegram = {
    WebApp: {
      ready: () => { readyCalls += 1; },
      expand: () => { expandCalls += 1; }
    }
  };
  runtime.state.loadedScript.dispatch("load");

  assert.equal(await runtime.window.__ITAM_TELEGRAM_READY__, runtime.window.Telegram.WebApp);
  assert.equal(readyCalls, 1);
  assert.equal(expandCalls, 1);
  assert.equal(runtime.state.fetches.at(-1).payload.event, "telegram_sdk_ready");
});

test("preloaded Telegram SDK is prepared exactly once", async () => {
  const runtime = createRuntime();
  vm.runInContext(bootSource, runtime.context);
  let readyCalls = 0;
  let expandCalls = 0;
  runtime.window.Telegram = {
    WebApp: {
      ready: () => { readyCalls += 1; },
      expand: () => { expandCalls += 1; }
    }
  };

  vm.runInContext(telegramSource, runtime.context);

  assert.equal(await runtime.window.__ITAM_TELEGRAM_READY__, runtime.window.Telegram.WebApp);
  assert.equal(readyCalls, 1);
  assert.equal(expandCalls, 1);
  assert.equal(runtime.state.loadedScript, undefined);
});

test("watchdog attributes a post-SDK stall to the app module", async () => {
  const runtime = createRuntime();
  vm.runInContext(bootSource, runtime.context);
  vm.runInContext(telegramSource, runtime.context);
  runtime.window.Telegram = {
    WebApp: {
      ready: () => {},
      expand: () => {}
    }
  };

  runtime.state.loadedScript.dispatch("load");
  await runtime.window.__ITAM_TELEGRAM_READY__;
  runtime.state.advanceTo(runtime.state.now + 15_000);

  const failure = runtime.state.fetches.find((entry) =>
    entry.payload.event === "boot_failed" && entry.payload.outcome === "timeout"
  );
  assert.equal(failure.payload.stage, "module");
  assert.ok(runtime.document.getElementById("itam-boot-recovery"));
});

test("Telegram SDK timeout resolves boot and records the failed stage", async () => {
  const runtime = createRuntime();
  vm.runInContext(bootSource, runtime.context);
  vm.runInContext(telegramSource, runtime.context);

  runtime.state.advanceTo(runtime.state.now + 7_000);

  assert.equal(await runtime.window.__ITAM_TELEGRAM_READY__, undefined);
  const failure = runtime.state.fetches.find((entry) =>
    entry.payload.event === "boot_failed" && entry.payload.stage === "telegram_sdk"
  );
  assert.equal(failure.payload.outcome, "timeout");
  assert.equal(runtime.document.getElementById("itam-boot-recovery"), null);
});
