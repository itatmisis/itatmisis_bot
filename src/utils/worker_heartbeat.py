"""Small, opt-in worker heartbeat files for local infrastructure monitoring."""
from __future__ import annotations

import json
import os
from pathlib import Path
import sys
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


def _process_alive(pid: int) -> bool:
    if pid <= 0:
        return False
    if sys.platform == "win32":
        # On Windows, signal.CTRL_C_EVENT == 0, so os.kill(pid, 0) broadcasts
        # CTRL_C_EVENT to the console process group instead of probing liveness.
        import ctypes

        PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
        STILL_ACTIVE = 259
        ERROR_ACCESS_DENIED = 5
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        handle = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
        if not handle:
            return ctypes.get_last_error() == ERROR_ACCESS_DENIED
        try:
            exit_code = ctypes.c_ulong()
            if not kernel32.GetExitCodeProcess(handle, ctypes.byref(exit_code)):
                return False
            return exit_code.value == STILL_ACTIVE
        finally:
            kernel32.CloseHandle(handle)
    os.kill(pid, 0)
    return True


def healthy(directory: Path, max_age: float = 180) -> bool:
    try:
        for name in ("polling", "scheduler", "mentorship", "credit"):
            data = json.loads((directory / f"{name}.json").read_text())
            if not _process_alive(int(data["pid"])):
                return False
            age = time.monotonic() - float(data["monotonic"])
            if not 0 <= age <= max_age:
                return False
        return True
    except (OSError, ValueError, TypeError, KeyError):
        return False


if __name__ == "__main__":
    directory = Path(os.getenv("WORKER_HEARTBEAT_DIR", "/tmp/itam-workers"))
    raise SystemExit(0 if healthy(directory) else 1)
