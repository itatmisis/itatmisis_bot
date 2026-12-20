#!/usr/bin/env python3
"""Add local health monitors during a brief, backed-up Kuma maintenance stop.

The database is modified only while Kuma is stopped. Existing monitors,
credentials and notification mappings are never updated. New alerts use the
existing notification for Daniil only.
"""
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import time


TARGET_CHECKS = ("community_runtime", "community_http", "tls_certificate")


def main():
    os.umask(0o077)
    path = Path("/opt/projects/uptime-kuma/data/kuma.db")
    backup = Path("/var/backups/server-apps/manual-infra-20260906") / f"kuma-before-health-{int(time.time())}.sqlite"
    connection = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    destination = sqlite3.connect(backup)
    connection.backup(destination)
    assert destination.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
    destination.close()
    connection.close()
    report = json.loads(Path("/run/itam-health/report.json").read_text())
    if time.time() - report["generated_at"] > 180:
        raise RuntimeError("Health collector is stale")
    missing_checks = [key for key in TARGET_CHECKS if key not in report["checks"]]
    if missing_checks:
        raise RuntimeError(
            "Health collector is missing required checks: " + ", ".join(missing_checks)
        )
    subprocess.run(["docker", "stop", "--time", "20", "uptime-kuma"], check=True)
    try:
        with sqlite3.connect(path) as connection:
            connection.execute("PRAGMA foreign_keys=ON")
            notification = connection.execute("SELECT id,user_id FROM notification WHERE name=? AND active=1", ("Notifications for Daniil",)).fetchall()
            if len(notification) != 1:
                raise RuntimeError("Expected the existing Daniil notification; no substitute recipients")
            notification_id, user_id = notification[0]
            added = []
            for key in TARGET_CHECKS:
                url = "http://127.0.0.1:18181/health/" + key
                if connection.execute("SELECT 1 FROM monitor WHERE url=?", (url,)).fetchone():
                    continue
                cursor = connection.execute("""
                    INSERT INTO monitor
                    (name, type, user_id, active, interval, retry_interval, maxretries,
                     url, method, accepted_statuscodes_json, timeout, description)
                    VALUES (?, 'http', ?, 1, 60, 20, 2, ?, 'GET', '["200-299"]', 10, ?)
                """, ("ITAM / " + key, user_id, url, "Local infrastructure probe; worker success, queues and backup data age. Host-wide outages require an external observer."))
                connection.execute("INSERT INTO monitor_notification (monitor_id, notification_id) VALUES (?,?)", (cursor.lastrowid, notification_id))
                added.append(key)
            assert connection.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        print("Added local Kuma checks: " + ", ".join(added))
    finally:
        subprocess.run(["docker", "start", "uptime-kuma"], check=True)
    print("Existing monitors and recipients unchanged; new alerts use Daniil's existing channel")


if __name__ == "__main__":
    main()
