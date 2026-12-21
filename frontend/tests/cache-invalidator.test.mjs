import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import { stripTypeScriptTypes } from "node:module";
import test from "node:test";
import vm from "node:vm";

async function loadApiModule(fetchImpl) {
  const raw = await readFile(new URL("../src/api.ts", import.meta.url), "utf8");
  const adminTracking = stripTypeScriptTypes(
    await readFile(new URL("../src/admin/errorTelemetry.ts", import.meta.url), "utf8")
  ).replace(/^export\s+/gm, "");
  const js = stripTypeScriptTypes(raw)
    .replace(/^import\s+[\s\S]*?from\s+["'][^"']+["'];?\s*$/gm, "")
    .replace(/^export\s+/gm, "")
    .replace(/import\.meta\.env\.VITE_API_BASE_URL/g, '""');

  const context = vm.createContext({
    Map,
    Set,
    Date,
    Number,
    Error,
    Headers,
    URLSearchParams,
    AbortController,
    fetch: fetchImpl,
    window: {
      __ITAM_CLIENT_REQUEST_ID__: "req-test-1",
      setTimeout,
      clearTimeout,
    },
  });
  vm.runInContext(
    `${adminTracking}\n${js}\nglobalThis.__exports = { api, request, downloadCsv, registerCacheInvalidator, clearGetCache, authenticate, resumeCmsSession, getSessionToken };`,
    context,
  );
  return context.__exports;
}

test("registerCacheInvalidator notifies on mutations, skips analytics/onboarding views, clears on auth, and unsubscribes cleanly", async () => {
  const calls = [];
  const fetchMock = async (url, init = {}) => {
    calls.push({ url, method: init.method || "GET" });
    if (url.endsWith("/api/v1/auth/telegram")) {
      return {
        ok: true,
        status: 200,
        json: async () => ({
          token: "tok-123",
          user: { id: 1 },
          events: [],
          applications: [],
          bootstrap_errors: [],
        }),
      };
    }
    if (url.endsWith("/api/v1/auth/me")) {
      return {
        ok: true,
        status: 200,
        json: async () => ({ id: 1 }),
      };
    }
    return {
      ok: true,
      status: 204,
      json: async () => undefined,
    };
  };

  const mod = await loadApiModule(fetchMock);
  const events = [];
  const unsubscribe = mod.registerCacheInvalidator((mode) => events.push(["a", mode]));
  mod.registerCacheInvalidator(() => {
    throw new Error("listener failure must not break requests");
  });
  mod.registerCacheInvalidator((mode) => events.push(["b", mode]));

  mod.clearGetCache();
  assert.deepEqual(events, [["a", "invalidate"], ["b", "invalidate"]]);

  events.length = 0;
  await mod.api.track("tab_opened", "tab", "today");
  await mod.api.recordOnboardingArticleView(42);
  assert.deepEqual(events, []);

  await mod.api.plan(77, true);
  assert.deepEqual(events, [["a", "invalidate"], ["b", "invalidate"]]);

  events.length = 0;
  await mod.authenticate("init-data");
  assert.equal(mod.getSessionToken(), "tok-123");
  assert.deepEqual(events, [
    ["a", "invalidate"],
    ["b", "invalidate"],
    ["a", "clear"],
    ["b", "clear"],
  ]);

  events.length = 0;
  unsubscribe();
  await mod.resumeCmsSession();
  assert.equal(mod.getSessionToken(), undefined);
  assert.deepEqual(events, [["b", "clear"]]);
});

test("student boot entry points do not statically import tanstack query, qrcode.react, or admin API", async () => {
  const [apiTs, mainTsx, appTsx] = await Promise.all([
    readFile(new URL("../src/api.ts", import.meta.url), "utf8"),
    readFile(new URL("../src/main.tsx", import.meta.url), "utf8"),
    readFile(new URL("../src/App.tsx", import.meta.url), "utf8"),
  ]);

  assert.doesNotMatch(apiTs, /@tanstack\/react-query|queryClient|\/api\/v1\/admin\//);
  assert.doesNotMatch(mainTsx, /@tanstack\/react-query|queryClient/);
  assert.doesNotMatch(appTsx, /from\s+["']qrcode\.react["']/);
});


test("admin HTTP failures emit only a section, a route template, and a status without waiting", { timeout: 1000 }, async () => {
  const events = [];
  let releaseTracking;
  const waitForTracking = new Promise((resolve) => { releaseTracking = resolve; });
  const mod = await loadApiModule(async (url, init) => {
    if (url === "/api/v1/analytics/events") {
      events.push(JSON.parse(init.body));
      await waitForTracking;
      return { ok: false, status: 500, json: async () => ({}) };
    }
    return { ok: false, status: 422, json: async () => ({ detail: "private server error" }) };
  });

  try {
    await assert.rejects(mod.request("/api/v1/admin/roles/users/713/legacy-rights/secret-name?token=private"), /private server error/);
    await assert.rejects(mod.downloadCsv("/api/v1/admin/events/555/plans.xlsx?query=private", "CSV failed"), /CSV failed/);
    await assert.rejects(mod.request("/api/v1/admin/roles/users?query=private"), /private server error/);
    await assert.rejects(mod.request("/api/v1/admin/unrecognized/private?token=private"), /private server error/);
    await assert.rejects(mod.request("/api/v1/me/profile?secret=private"), /private server error/);
    assert.deepEqual(events, [
      adminError("roles", "/api/v1/admin/roles/users/{user_id}/legacy-rights/{right_name}"),
      adminError("events", "/api/v1/admin/events/{event_id}/plans.xlsx"),
      adminError("roles", "/api/v1/admin/roles/users"),
    ]);
  } finally {
    releaseTracking();
  }
  await new Promise((resolve) => setTimeout(resolve, 0));
  assert.equal(events.length, 3, "a telemetry HTTP failure must not emit telemetry");
});

function adminError(section, endpoint, httpStatus = 422) {
  return {
    event_name: "admin_action_error",
    schema_version: 1,
    entity_id: null,
    properties: { section, endpoint, http_status: httpStatus },
  };
}

test("transport errors have null status and intentional cancellation is not tracked", async () => {
  const events = [];
  const offline = new TypeError("private network error");
  const aborted = new Error("cancelled");
  aborted.name = "AbortError";
  const mod = await loadApiModule(async (url, init) => {
    if (url === "/api/v1/analytics/events") {
      events.push(JSON.parse(init.body));
      throw offline;
    }
    if (url.includes("/roles")) throw aborted;
    throw offline;
  });
  const cancelled = new AbortController();
  cancelled.abort("intentional");
  await assert.rejects(mod.request("/api/v1/admin/roles"), (error) => error === aborted);
  await assert.rejects(mod.request("/api/v1/admin/events", { signal: cancelled.signal }), (error) => error === offline);
  await assert.rejects(mod.request("/api/v1/admin/media/images", { method: "POST" }), (error) => error === offline);
  await assert.rejects(mod.downloadCsv("/api/v1/admin/analytics/events.csv?query=private", "CSV failed"), (error) => error === offline);
  assert.deepEqual(events, [
    adminError("media", "/api/v1/admin/media/images", null),
    adminError("analytics", "/api/v1/admin/analytics/events.csv", null),
  ]);
});
