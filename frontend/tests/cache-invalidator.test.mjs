import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import { stripTypeScriptTypes } from "node:module";
import test from "node:test";
import vm from "node:vm";

async function loadApiModule(fetchImpl) {
  const raw = await readFile(new URL("../src/api.ts", import.meta.url), "utf8");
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
    `${js}\nglobalThis.__exports = { api, registerCacheInvalidator, clearGetCache, authenticate, resumeCmsSession, getSessionToken };`,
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
