# ITAM outbound Telegram relay

This Worker relays the existing long-polling Bot API transport, not webhooks.
It only forwards to `api.telegram.org`, uses a fixed bot token in a Worker
secret, and requires both a separate bearer secret and the production egress IP.
Bot tokens never appear in public relay URLs. Bodies stream without caching.
Invocation logs and traces are disabled; only sanitized transport errors are logged.

Deployed endpoint: `https://itam-telegram-api-proxy.danyefimoff.workers.dev`.
Version on 2026-09-04: `9a422ff6-a8e7-4793-b8c9-25096790ff59`.
Container probes returned HTTP 200 for `getMe` (0.20 s, `itatmisis_bot`) and
`getWebhookInfo` (0.17 s, no webhook), and HTTP 403 without authentication.
Production bot activated after explicit approval at 2026-09-04 12:15:11 UTC.
Bot revision: `7dc7b36`; container: `3c2e895b7bc2`. Polling started and queued
updates were handled. API, CMS, Redis and PostgreSQL containers were unchanged.
Rollback image: `itam-prod-bot-bot:rollback-before-proxy-7dc7b36`.
Protected pre-change runtime/source backup:
`/var/backups/server-apps/manual-itam-proxy-7dc7b36-before.tar.gz` (mode 600).
Use Compose for preflight containers: plain `docker run --env-file` does not
parse quoted values the same way as Compose. Do not print validation exceptions
that could include environment values.
Use the aiohttp-based `probe.py`: Cloudflare rejects Python urllib's default
User-Agent with error 1010 before the request reaches this Worker.

## Provision and validate

Use Wrangler 4.129.0 or newer; authenticate with `wrangler whoami` first.

1. `wrangler types` and `wrangler deploy --dry-run`.
2. `node --test worker.test.mjs`.
3. `python provision.py /absolute/path/to/wrangler/bin/wrangler.js` provisions
   `BOT_TOKEN` and `PROXY_SECRET` over encrypted connections without printing
   them. It creates a mode-600 `.env.telegram-proxy` on the production host;
   this file is **not active** and is intentionally outside Compose env files.
4. `wrangler deploy`. No DNS or webhook changes are needed.
5. From the production container, call `/api/getMe` and `/api/getWebhookInfo`
   with the staged bearer key. Never call `getUpdates` while the bot is polling.
   `/health` only confirms the relay process, not Telegram connectivity.

## Activate only with explicit bot-restart approval

Deploy the Python changes and add `TELEGRAM_API_PROXY_URL` (HTTPS origin only)
and `TELEGRAM_API_PROXY_SECRET` to the runtime environment. Recreate **only**
the bot after approval. Record its previous image, configuration and container
identity first. Do not use the all-services deployment script.

Verify received updates and replies after activation. Rollback means removing
both settings and recreating the bot on its previous image, also with approval.
There is no automatic fallback/retry for message sends: that could duplicate
messages after an ambiguous network failure. Long polling retains its existing
retry behavior. Queue acknowledgements and webhook settings are unchanged.

Rotate the independent proxy key in both Cloudflare and the runtime environment
during an approved maintenance window. Do not paste credentials into logs/chat.
