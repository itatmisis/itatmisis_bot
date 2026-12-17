import { createHash, timingSafeEqual } from "node:crypto";

/** @param {string} value */
const digest = (value) => createHash("sha256").update(value).digest();
/** @param {number} status @param {string} description */
const reply = (status, description) => Response.json(
  { ok: status === 200, description },
  { status, headers: { "Cache-Control": "no-store" } },
);

/** @type {ExportedHandler<Env>} */
export default {
  async fetch(request, env) {
    const url = new URL(request.url);
    if (url.pathname === "/health" && request.method === "GET") {
      return reply(200, "Proxy running; upstream not checked");
    }
    if (!env.BOT_TOKEN || !env.PROXY_SECRET || !env.ALLOWED_IP) {
      return reply(503, "Proxy not configured");
    }
    const authorized = timingSafeEqual(
      digest(request.headers.get("Authorization") || ""),
      digest(`Bearer ${env.PROXY_SECRET}`),
    );
    if (!authorized || request.headers.get("CF-Connecting-IP") !== env.ALLOWED_IP) {
      return reply(403, "Forbidden");
    }
    if (!["GET", "POST"].includes(request.method) || url.search) {
      return reply(400, "Unsupported request");
    }
    const api = /^\/api\/([A-Za-z][A-Za-z0-9]{0,79})$/.exec(url.pathname);
    const file = /^\/file\/([A-Za-z0-9_-]+\/[A-Za-z0-9_.-]+)$/.exec(url.pathname);
    if (!api && !(file && request.method === "GET")) return reply(404, "Not found");
    let path;
    if (api) path = `/bot${env.BOT_TOKEN}/${api[1]}`;
    else if (file) path = `/file/bot${env.BOT_TOKEN}/${file[1]}`;
    else return reply(404, "Not found");
    const headers = new Headers();
    for (const name of ["Content-Type", "Range"]) {
      const value = request.headers.get(name);
      if (value !== null) headers.set(name, value);
    }
    try {
      const upstream = await fetch(`https://api.telegram.org${path}`, {
        method: request.method,
        headers,
        body: request.method === "POST" ? request.body : undefined,
        redirect: "manual",
        signal: AbortSignal.timeout(90000),
        cf: { cacheTtl: 0, cacheEverything: false },
      });
      // Never expose a redirect containing a bot token, or forward credentials.
      if (upstream.status >= 300 && upstream.status < 400) return reply(502, "Unexpected upstream redirect");
      const responseHeaders = new Headers({ "Cache-Control": "no-store" });
      for (const name of ["Content-Type", "Content-Length", "Content-Range", "Retry-After"]) {
        const value = upstream.headers.get(name);
        if (value !== null) responseHeaders.set(name, value);
      }
      return new Response(upstream.body, { status: upstream.status, headers: responseHeaders });
    } catch {
      // Do not log exceptions: fetch errors can contain the upstream bot token.
      console.error(JSON.stringify({ event: "telegram_upstream_unavailable" }));
      return reply(502, "Telegram upstream unavailable");
    }
  },
};
