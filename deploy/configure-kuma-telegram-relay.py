#!/usr/bin/env python3
"""Route critical ITAM Kuma alerts through the existing Telegram API relay.

The production host cannot reliably reach api.telegram.org directly.  This
script keeps the existing recipient, stores no new bot token, and replaces the
direct Telegram mapping only for the three critical Community monitors.  Kuma
is stopped while its SQLite database is changed and an integrity-checked backup
is created first.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import sqlite3
import subprocess
import time
from urllib.parse import urlsplit


DATABASE = Path("/opt/projects/uptime-kuma/data/kuma.db")
BACKUP_DIRECTORY = Path("/var/backups/server-apps/manual-infra-20260906")
BOT_CONTAINER = "itam-prod-bot-bot-1"
KUMA_CONTAINER = "uptime-kuma"
RECIPIENTS = (
    ("Notifications for Daniil", "Notifications for Daniil via Telegram relay"),
    ("Telegram Alerts for Gleb", "Telegram Alerts for Gleb via Telegram relay"),
)
TARGET_MONITORS = (
    "ITAM / containers_system",
    "ITAM / community_worker",
    "ITAM / community_runtime",
)
RESEND_INTERVAL = 5


def _container_environment(container: str) -> dict[str, str]:
    raw = subprocess.check_output(
        ["docker", "inspect", "--format", "{{json .Config.Env}}", container],
        text=True,
    )
    values = {}
    for item in json.loads(raw):
        name, separator, value = item.partition("=")
        if separator:
            values[name] = value
    return values


def _relay_url(value: str) -> str:
    parsed = urlsplit(value)
    if (
        parsed.scheme != "https"
        or not parsed.hostname
        or parsed.username
        or parsed.password
        or parsed.query
        or parsed.fragment
    ):
        raise RuntimeError("TELEGRAM_API_PROXY_URL must be a credential-free HTTPS URL")
    return value.rstrip("/") + "/api/sendMessage"


def _webhook_config(
    proxy_url: str,
    proxy_secret: str,
    chat_id: object,
    notification_name: str,
) -> str:
    if not proxy_secret:
        raise RuntimeError("TELEGRAM_API_PROXY_SECRET is empty")
    body = json.dumps(
        {"chat_id": str(chat_id), "text": "__MESSAGE__"},
        ensure_ascii=False,
        separators=(",", ":"),
    ).replace('"__MESSAGE__"', "{{ msg | json }}")
    headers = json.dumps(
        {
            "Authorization": f"Bearer {proxy_secret}",
            "Content-Type": "application/json",
        },
        separators=(",", ":"),
    )
    return json.dumps(
        {
            "type": "webhook",
            "webhookURL": _relay_url(proxy_url),
            "webhookContentType": "custom",
            "webhookCustomBody": body,
            "webhookAdditionalHeaders": headers,
            "name": notification_name,
            "isDefault": False,
            "applyExisting": False,
        },
        ensure_ascii=False,
        separators=(",", ":"),
    )


def _backup_database() -> Path:
    BACKUP_DIRECTORY.mkdir(parents=True, exist_ok=True)
    backup = BACKUP_DIRECTORY / f"kuma-before-telegram-relay-{int(time.time())}.sqlite"
    source = sqlite3.connect(f"file:{DATABASE}?mode=ro", uri=True)
    destination = sqlite3.connect(backup)
    try:
        source.backup(destination)
        if destination.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
            raise RuntimeError("Kuma backup failed integrity_check")
    finally:
        destination.close()
        source.close()
    os.chmod(backup, 0o600)
    return backup


def main() -> None:
    environment = _container_environment(BOT_CONTAINER)
    proxy_url = environment.get("TELEGRAM_API_PROXY_URL", "")
    proxy_secret = environment.get("TELEGRAM_API_PROXY_SECRET", "")
    _relay_url(proxy_url)
    kuma_environment = _container_environment(KUMA_CONTAINER)
    if "--dns-result-order=ipv4first" not in kuma_environment.get(
        "NODE_OPTIONS", ""
    ).split():
        raise RuntimeError(
            "Uptime Kuma must prefer IPv4 because the relay allowlist uses the "
            "production IPv4 address"
        )
    backup = _backup_database()

    subprocess.run(["docker", "stop", "--time", "20", KUMA_CONTAINER], check=True)
    try:
        with sqlite3.connect(DATABASE) as connection:
            connection.execute("PRAGMA foreign_keys=ON")
            relay_ids = []
            direct_ids = []
            for direct_name, relay_name in RECIPIENTS:
                direct_rows = connection.execute(
                    "SELECT id,user_id,config FROM notification "
                    "WHERE name=? AND active=1",
                    (direct_name,),
                ).fetchall()
                if len(direct_rows) != 1:
                    raise RuntimeError(
                        f"Expected exactly one active notification named {direct_name!r}"
                    )
                direct_id, user_id, direct_config = direct_rows[0]
                chat_id = json.loads(direct_config).get("telegramChatID")
                if chat_id in (None, ""):
                    raise RuntimeError(
                        f"Existing notification {direct_name!r} has no Telegram chat ID"
                    )

                config = _webhook_config(
                    proxy_url,
                    proxy_secret,
                    chat_id,
                    relay_name,
                )
                relay_rows = connection.execute(
                    "SELECT id,user_id FROM notification WHERE name=?",
                    (relay_name,),
                ).fetchall()
                if relay_rows:
                    if len(relay_rows) != 1 or relay_rows[0][1] != user_id:
                        raise RuntimeError(
                            f"Unexpected existing relay notification owner for {relay_name!r}"
                        )
                    relay_id = relay_rows[0][0]
                    connection.execute(
                        "UPDATE notification SET active=1,config=? WHERE id=?",
                        (config, relay_id),
                    )
                else:
                    cursor = connection.execute(
                        "INSERT INTO notification "
                        "(name,active,user_id,is_default,config) VALUES (?,1,?,0,?)",
                        (relay_name, user_id, config),
                    )
                    relay_id = cursor.lastrowid
                direct_ids.append(direct_id)
                relay_ids.append(relay_id)

            monitor_rows = connection.execute(
                "SELECT id,name FROM monitor WHERE name IN (?,?,?) AND active=1",
                TARGET_MONITORS,
            ).fetchall()
            if {row[1] for row in monitor_rows} != set(TARGET_MONITORS):
                raise RuntimeError("One or more critical Community monitors are missing")
            for monitor_id, _name in monitor_rows:
                for relay_id in relay_ids:
                    mapping_rows = connection.execute(
                        "SELECT id FROM monitor_notification "
                        "WHERE monitor_id=? AND notification_id=? ORDER BY id",
                        (monitor_id, relay_id),
                    ).fetchall()
                    if not mapping_rows:
                        connection.execute(
                            "INSERT INTO monitor_notification "
                            "(monitor_id,notification_id) VALUES (?,?)",
                            (monitor_id, relay_id),
                        )
                    elif len(mapping_rows) > 1:
                        connection.executemany(
                            "DELETE FROM monitor_notification WHERE id=?",
                            mapping_rows[1:],
                        )
                for direct_id in direct_ids:
                    connection.execute(
                        "DELETE FROM monitor_notification "
                        "WHERE monitor_id=? AND notification_id=?",
                        (monitor_id, direct_id),
                    )
                connection.execute(
                    "UPDATE monitor SET resend_interval=? WHERE id=?",
                    (RESEND_INTERVAL, monitor_id),
                )
            if connection.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
                raise RuntimeError("Kuma database failed integrity_check after update")
    finally:
        subprocess.run(["docker", "start", KUMA_CONTAINER], check=True)

    print(
        f"Configured {len(RECIPIENTS)} relay recipients for "
        f"{len(TARGET_MONITORS)} monitors"
    )
    print(f"Integrity-checked rollback backup: {backup}")
    print("Recipients unchanged; direct Telegram mappings replaced only for critical monitors")


if __name__ == "__main__":
    main()
