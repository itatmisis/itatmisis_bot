from __future__ import annotations

import logging
from time import monotonic
from typing import Any

log = logging.getLogger(__name__)


class DatabaseBusy(RuntimeError):
    """The bounded connection acquisition deadline was exceeded."""


class _Acquisition:
    def __init__(self, pool: BoundedPool, timeout: float) -> None:
        self.pool = pool
        self.timeout = timeout
        self.connection: Any = None

    async def _acquire(self) -> Any:
        started = monotonic()
        self.pool.waiting += 1
        try:
            self.connection = await self.pool.raw.acquire(timeout=self.timeout)
            return self.connection
        except TimeoutError:
            self.pool.acquire_timeouts += 1
            raise DatabaseBusy("database connection acquisition timed out") from None
        finally:
            self.pool.waiting -= 1
            elapsed = (monotonic() - started) * 1000
            if elapsed >= 100 or self.connection is None:
                log.warning(
                    "database_acquire outcome=%s duration_ms=%s pool_waiting=%s",
                    "success" if self.connection is not None else "unavailable",
                    round(elapsed, 1), self.pool.waiting,
                )

    def __await__(self) -> Any:
        return self._acquire().__await__()

    async def __aenter__(self) -> Any:
        return await self._acquire()

    async def __aexit__(self, *_exc: Any) -> None:
        # Reset has its own budget; a short acquisition deadline must not also
        # terminate a healthy connection during reset/cancellation cleanup.
        await self.pool.raw.release(self.connection, timeout=5)


class BoundedPool:
    """Apply the same acquisition deadline to contexts and pool shortcuts."""

    def __init__(self, raw: Any, *, acquire_timeout: float) -> None:
        self.raw = raw
        self.acquire_timeout = acquire_timeout
        self.waiting = 0
        self.acquire_timeouts = 0

    def acquire(self, *, timeout: float | None = None) -> _Acquisition:
        budget = self.acquire_timeout if timeout is None else min(timeout, self.acquire_timeout)
        return _Acquisition(self, budget)

    async def execute(self, query: str, *args: Any, **kwargs: Any) -> Any:
        async with self.acquire() as connection:
            return await connection.execute(query, *args, **kwargs)

    async def executemany(self, query: str, args: Any, **kwargs: Any) -> Any:
        async with self.acquire() as connection:
            return await connection.executemany(query, args, **kwargs)

    async def fetch(self, query: str, *args: Any, **kwargs: Any) -> Any:
        async with self.acquire() as connection:
            return await connection.fetch(query, *args, **kwargs)

    async def fetchrow(self, query: str, *args: Any, **kwargs: Any) -> Any:
        async with self.acquire() as connection:
            return await connection.fetchrow(query, *args, **kwargs)

    async def fetchval(self, query: str, *args: Any, **kwargs: Any) -> Any:
        async with self.acquire() as connection:
            return await connection.fetchval(query, *args, **kwargs)

    def __getattr__(self, name: str) -> Any:
        return getattr(self.raw, name)
