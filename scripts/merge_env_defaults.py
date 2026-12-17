#!/usr/bin/env python3
"""Add missing non-secret defaults to an existing dotenv file atomically."""

from __future__ import annotations

import argparse
import os
from pathlib import Path
import re
import tempfile


KEY = re.compile(r"^[A-Z][A-Z0-9_]*$")


def read_defaults(path: Path) -> list[tuple[str, str]]:
    values: list[tuple[str, str]] = []
    for number, raw_line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        key, separator, value = line.partition("=")
        if not separator or not KEY.fullmatch(key):
            raise ValueError(f"invalid dotenv default at {path}:{number}")
        values.append((key, value))
    return values


def merge(target: Path, defaults: Path) -> list[str]:
    original = target.read_text(encoding="utf-8") if target.exists() else ""
    existing = {
        match.group(1)
        for match in re.finditer(r"(?m)^([A-Z][A-Z0-9_]*)=", original)
    }
    additions = [(key, value) for key, value in read_defaults(defaults) if key not in existing]
    if not additions:
        return []
    merged = original
    if merged and not merged.endswith("\n"):
        merged += "\n"
    merged += "".join(f"{key}={value}\n" for key, value in additions)
    target.parent.mkdir(parents=True, exist_ok=True)
    mode = target.stat().st_mode & 0o777 if target.exists() else 0o600
    descriptor, temporary_name = tempfile.mkstemp(dir=target.parent, prefix=f".{target.name}.")
    temporary = Path(temporary_name)
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
            handle.write(merged)
            handle.flush()
            os.fsync(handle.fileno())
        os.chmod(temporary, mode)
        os.replace(temporary, target)
    finally:
        temporary.unlink(missing_ok=True)
    return [key for key, _value in additions]


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("target", type=Path)
    parser.add_argument("defaults", type=Path)
    arguments = parser.parse_args()
    added = merge(arguments.target, arguments.defaults)
    print("added keys: " + (", ".join(added) if added else "none"))


if __name__ == "__main__":
    main()
