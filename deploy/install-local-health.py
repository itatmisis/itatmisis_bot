#!/usr/bin/env python3
"""Install local probes without changing service access or notification recipients."""
import json
import os
from pathlib import Path
import shutil
import subprocess


def install(source, target, mode=0o644):
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(source, target)
    target.chmod(mode)


def main():
    source = Path(__file__).resolve().parent
    config_path = Path("/etc/itam-health/inventory.json")
    daemons = {
        "system": {"prefix": [], "ignored": {
            "itam-prod-bot-migrate-1": "Successful one-shot migration; expected to be stopped",
            "misis-welcome-bot-backend-1": "Legacy rootful duplicate; current service runs under misis-bot",
            "misis-welcome-bot-vk_bot-1": "Stopped legacy rootful bot retained for rollback",
            "misis-welcome-bot-telegram_bot-1": "Stopped legacy rootful bot retained for rollback",
            "misis-singbox-rootful-retired-20260805": "Previously retired container retained for rollback",
            "misis-singbox": "Retired rootful proxy; replacement rootless proxy is running",
        }},
        "misis_bot": {"prefix": ["sudo", "-u", "misis-bot", "env", "XDG_RUNTIME_DIR=/run/user/1003", "DOCKER_HOST=unix:///run/user/1003/docker.sock"], "ignored": {}},
        "agaverd": {"prefix": ["sudo", "-u", "agaverd", "env", "XDG_RUNTIME_DIR=/run/user/1001", "DOCKER_HOST=unix:///run/user/1001/docker.sock"], "ignored": {}},
    }
    if not config_path.exists():
        for daemon in daemons.values():
            names = subprocess.check_output(daemon["prefix"] + ["docker", "ps", "-a", "--format", "{{.Names}}"], text=True).split()
            daemon["expected"] = sorted(n for n in names if n not in daemon["ignored"] and not n.startswith(("runner-", "itam-infra-test-")))
        config_path.parent.mkdir(parents=True, exist_ok=True)
        config_path.write_text(json.dumps({"daemons": daemons}, indent=2))
        config_path.chmod(0o644)
    install(source / "server-health.py", Path("/usr/local/sbin/itam-server-health"), 0o755)
    install(source / "post-reboot-check", Path("/usr/local/sbin/post-reboot-check"), 0o750)
    install(source / "prune-build-cache.sh", Path("/usr/local/sbin/itam-prune-build-cache"), 0o750)
    for path in list(source.glob("itam-health-*.service")) + list(source.glob("itam-health-*.timer")) + list(source.glob("itam-build-cache.*")):
        install(path, Path("/etc/systemd/system") / path.name)
    subprocess.run(["systemd-analyze", "verify", "/etc/systemd/system/itam-health-collect.service", "/etc/systemd/system/itam-health-http.service", "/etc/systemd/system/itam-build-cache.service"], check=True)
    subprocess.run(["systemctl", "daemon-reload"], check=True)
    subprocess.run(["systemctl", "start", "itam-health-collect.service"], check=True)
    subprocess.run(["systemctl", "enable", "--now", "itam-health-collect.timer", "itam-health-http.service", "itam-build-cache.timer"], check=True)
    print("Local checks installed at http://127.0.0.1:18181/status.json")


if __name__ == "__main__":
    main()
