import { test } from "node:test";
import assert from "node:assert/strict";
import worker from "./worker.mjs";

const env = { BOT_TOKEN: "123:test-token", PROXY_SECRET: "test-secret", ALLOWED_IP: "192.0.2.1" };
const request = (path, options = {}) => new Request(`https://proxy.test${path}`, {
  headers: { Authorization: "Bearer test-secret", "CF-Connecting-IP": "192.0.2.1", "Content-Type": "application/json" },
  ...options,
});

test("health does not imply upstream is available", async () => {
  assert.equal((await worker.fetch(request("/health"), {})).status, 200);
});
test("missing configuration fails closed", async () => {
  assert.equal((await worker.fetch(request("/api/getMe"), {})).status, 503);
});
test("requires both server IP and secret", async () => {
  for (const headers of [{}, { Authorization: "Bearer test-secret" }, { "CF-Connecting-IP": env.ALLOWED_IP }, { Authorization: "Bearer wrong", "CF-Connecting-IP": env.ALLOWED_IP }]) {
    assert.equal((await worker.fetch(request("/api/getMe", { headers }), env)).status, 403);
  }
});
test("rejects unsupported paths, query strings and methods", async () => {
  for (const path of ["/https://example.com", "/bot123:test/getMe", "/file/a/b/c", "/api/getMe/other"]) {
    assert.equal((await worker.fetch(request(path), env)).status, 404);
  }
  assert.equal((await worker.fetch(request("/api/getMe?token=x"), env)).status, 400);
  assert.equal((await worker.fetch(request("/api/getMe", { method: "PUT" }), env)).status, 400);
});
test("streams API, polling, uploads and files without forwarding auth", async (t) => {
  t.mock.method(globalThis, "fetch", async (url, init) => {
    assert.ok(url.startsWith("https://api.telegram.org/"));
    assert.equal(init.headers.get("Authorization"), null);
    assert.equal(init.redirect, "manual");
    if (init.method === "POST") assert.equal(await new Response(init.body).text(), '{"timeout":30}');
    return new Response("payload", { headers: { "Content-Type": "application/json", "Set-Cookie": "no" } });
  });
  for (const path of ["/api/getUpdates", "/api/sendDocument"]) {
    const result = await worker.fetch(request(path, { method: "POST", body: '{"timeout":30}' }), env);
    assert.equal(await result.text(), "payload");
    assert.equal(result.headers.get("Cache-Control"), "no-store");
    assert.equal(result.headers.get("Set-Cookie"), null);
  }
  assert.equal((await worker.fetch(request("/file/photos/file_1.jpg"), env)).status, 200);
});
test("preserves Telegram 429, rejects redirects, sanitizes transport errors", async (t) => {
  const mocked = t.mock.method(globalThis, "fetch", async () => new Response('{"ok":false}', { status: 429, headers: { "Retry-After": "5" } }));
  const limited = await worker.fetch(request("/api/getMe"), env);
  assert.equal(limited.status, 429);
  assert.equal(limited.headers.get("Retry-After"), "5");
  mocked.mock.mockImplementation(async () => new Response(null, { status: 302, headers: { Location: `https://api.telegram.org/bot${env.BOT_TOKEN}/getMe` } }));
  assert.equal((await worker.fetch(request("/api/getMe"), env)).status, 502);
  mocked.mock.mockImplementation(async () => { throw new Error(env.BOT_TOKEN); });
  t.mock.method(console, "error", (line) => assert.ok(!line.includes(env.BOT_TOKEN)));
  assert.ok(!(await (await worker.fetch(request("/api/getMe"), env)).text()).includes(env.BOT_TOKEN));
});
