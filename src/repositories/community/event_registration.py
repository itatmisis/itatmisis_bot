"""An event closes when all its dates are terminal, not when just one date ends."""

from __future__ import annotations

import asyncpg


# Group once for event lists. No row means the event has no schedule, not that it ended.
SCHEDULE_STATE_SQL = """
    SELECT event_id, bool_and(status IN ('cancelled', 'completed')) AS closed
    FROM event_occurrences GROUP BY event_id
"""


async def schedule_is_closed(
    connection: asyncpg.Connection | asyncpg.pool.PoolConnectionProxy, event_id: int,
) -> bool:
    return bool(await connection.fetchval(
        "SELECT closed FROM (" + SCHEDULE_STATE_SQL + ") schedule WHERE event_id = $1", event_id,
    ))
