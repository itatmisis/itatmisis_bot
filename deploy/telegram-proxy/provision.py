"""Provision relay secrets without printing them or changing the running bot.

Usage: python provision.py /absolute/path/to/wrangler/bin/wrangler.js
The staged server file is deliberately NOT included by Docker Compose.
"""
import json
import subprocess
import sys
from pathlib import Path

REMOTE = r'''
import json, os, secrets, subprocess
path = "/home/onixx/bot-dev/.env.telegram-proxy"
try:
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
except FileExistsError:
    with open(path) as f:
        key = f.read().strip().split("=", 1)[1]
else:
    key = secrets.token_urlsafe(48)
    with os.fdopen(fd, "w") as f:
        f.write("TELEGRAM_API_PROXY_SECRET=" + key + "\n")
token = subprocess.check_output([
    "docker", "exec", "itam-prod-bot-bot-1", "python", "-c",
    "import os; print(os.environ['BOT_TOKEN'])"
], text=True).strip()
print(json.dumps({"BOT_TOKEN": token, "PROXY_SECRET": key}))
'''

if __name__ == "__main__":
    result = subprocess.run(
        ["ssh", "-o", "BatchMode=yes", "itam", "python3 -"],
        input=REMOTE, text=True, capture_output=True, check=True,
    )
    secrets_payload = json.loads(result.stdout)
    assert set(secrets_payload) == {"BOT_TOKEN", "PROXY_SECRET"}
    subprocess.run(
        ["node", sys.argv[1], "secret", "bulk"],
        input=json.dumps(secrets_payload), text=True, check=True,
        cwd=Path(__file__).parent,
    )
    print("Secrets provisioned. Bot configuration and process left unchanged.")
