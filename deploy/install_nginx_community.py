#!/usr/bin/env python3
"""Idempotently include the Community Platform routes in ITAM's TLS server."""

from __future__ import annotations

import argparse
from pathlib import Path
import shutil


INCLUDE = "    include /etc/nginx/snippets/itam-community.conf;\n"
MARKER = "    client_max_body_size 100m;\n\n    location /api/ {"


def install(config: Path, backup: Path) -> bool:
    source = config.read_text(encoding="utf-8")
    if INCLUDE.strip() in source:
        return False
    if source.count(MARKER) != 1:
        raise ValueError("expected one ITAM TLS server marker; refusing to edit")
    if backup.exists():
        raise FileExistsError(f"backup already exists: {backup}")
    shutil.copy2(config, backup)
    updated = source.replace(
        MARKER,
        f"    client_max_body_size 100m;\n\n{INCLUDE}\n    location /api/ {{",
        1,
    )
    config.write_text(updated, encoding="utf-8")
    shutil.copymode(backup, config)
    return True


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("config", type=Path)
    parser.add_argument("backup", type=Path)
    arguments = parser.parse_args()
    changed = install(arguments.config, arguments.backup)
    print("nginx include installed" if changed else "nginx include already present")


if __name__ == "__main__":
    main()
