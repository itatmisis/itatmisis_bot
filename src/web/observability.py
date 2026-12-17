from __future__ import annotations

from contextvars import ContextVar, Token
from dataclasses import dataclass
from pathlib import Path
from typing import Any


_request_id: ContextVar[str] = ContextVar("request_id", default="unknown")


def bind_request_id(request_id: str) -> Token[str]:
    """Bind a safe request identifier for logs emitted by the current task."""

    return _request_id.set(request_id)


def reset_request_id(token: Token[str]) -> None:
    _request_id.reset(token)


def current_request_id() -> str:
    return _request_id.get()


def exception_location(error: BaseException) -> str:
    """Return a code location without rendering a possibly sensitive error."""

    traceback = error.__traceback__
    if traceback is None:
        return "unknown"
    while traceback.tb_next is not None:
        traceback = traceback.tb_next
    frame = traceback.tb_frame
    return f"{Path(frame.f_code.co_filename).name}:{traceback.tb_lineno}:{frame.f_code.co_name}"


@dataclass(frozen=True)
class PoolSnapshot:
    size: int | None
    idle: int | None
    used: int | None
    maximum: int | None


def pool_snapshot(pool: Any) -> PoolSnapshot:
    """Read public asyncpg pool counters without depending on pool internals.

    Test doubles and startup states may not expose these methods, so failure to
    sample the pool must never interfere with serving a request.
    """

    def read(method_name: str) -> int | None:
        method = getattr(pool, method_name, None)
        if not callable(method):
            return None
        try:
            value = method()
        except Exception:
            return None
        return value if isinstance(value, int) and value >= 0 else None

    size = read("get_size")
    idle = read("get_idle_size")
    maximum = read("get_max_size")
    used = size - idle if size is not None and idle is not None else None
    return PoolSnapshot(size=size, idle=idle, used=used, maximum=maximum)
