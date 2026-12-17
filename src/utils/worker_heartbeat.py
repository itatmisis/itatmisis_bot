"""Small, opt-in worker heartbeat files for local infrastructure monitoring."""
from __future__ import annotations

import json
import os
from pathlib import Path
import time


class WorkerHeartbeat:
    def __init__(self, name: str) -> None:
        directory = os.getenv("WORKER_HEARTBEAT_DIR")
        self.path = Path(directory) / f"{name}.json" if directory else None
        self.last_write = 0.0
        if self.path:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            # Constructing a transport is not a successful worker cycle and
            # must not delete another process's evidence of progress.

    def beat(self) -> None:
        now = time.monotonic()
        if self.path is None or now - self.last_write < 15:
            return
        temporary = self.path.with_suffix(".tmp")
        temporary.write_text(json.dumps({
            "pid": os.getpid(), "monotonic": now, "completed_at": time.time(),
        }), encoding="utf-8")
        temporary.replace(self.path)
        self.last_write = now


def healthy(directory: Path, max_age: float = 180) -> bool:
    try:
        for name in ("polling", "scheduler", "mentorship"):
            data = json.loads((directory / f"{name}.json").read_text())
            os.kill(int(data["pid"]), 0)
            age = time.monotonic() - float(data["monotonic"])
            if not 0 <= age <= max_age:
                return False
        return True
    except (OSError, ValueError, TypeError, KeyError):
        return False


if __name__ == "__main__":
    directory = Path(os.getenv("WORKER_HEARTBEAT_DIR", "/tmp/itam-workers"))
    raise SystemExit(0 if healthy(directory) else 1)
