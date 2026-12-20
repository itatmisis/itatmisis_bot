"""Read-only container probe: no getUpdates and no user-facing messages."""
import subprocess

REMOTE = r'''
import json, subprocess
with open("/home/onixx/bot-dev/.env.telegram-proxy") as f:
    key = f.read().strip().split("=", 1)[1]
code = r"""
import asyncio, aiohttp, json, sys, time
key = json.load(sys.stdin)["key"]
origin = "https://itam-telegram-api-proxy.danyefimoff.workers.dev"
async def run():
    async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=25)) as client:
        for method in ["getMe", "getWebhookInfo"]:
            start = time.monotonic()
            async with client.post(origin + "/api/" + method, json={},
                    headers={"Authorization": "Bearer " + key}) as response:
                data = await response.json()
                result = data.get("result", {})
                print(json.dumps({"method": method, "http": response.status, "ok": data.get("ok"),
                    "seconds": round(time.monotonic()-start, 2),
                    "username": result.get("username"),
                    "webhook_configured": bool(result.get("url")) if method == "getWebhookInfo" else None}))
                assert response.status == 200 and data.get("ok")
        async with client.post(origin + "/api/getMe", json={}) as response:
            print("unauthenticated_http=" + str(response.status))
            assert response.status == 403
asyncio.run(run())
"""
result = subprocess.run(["docker", "exec", "-i", "itam-prod-bot-bot-1", "python", "-c", code],
    input=json.dumps({"key": key}), text=True)
raise SystemExit(result.returncode)
'''

if __name__ == "__main__":
    subprocess.run(["ssh", "-o", "BatchMode=yes", "itam", "python3 -"], input=REMOTE, text=True, check=True)
