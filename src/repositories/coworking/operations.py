from __future__ import annotations

from typing import Literal

import asyncpg


OperationReservation = Literal["new", "completed", "pending", "failed", "conflict"]


class CoworkingOperationRepositoryPostgres:
    """Durable guard against repeated status changes and duplicate broadcasts."""

    def __init__(self, pool: asyncpg.Pool) -> None:
        self.pool = pool

    async def reserve(
        self,
        *,
        idempotency_key: str,
        actor_id: int,
        action: str,
        request_fingerprint: str,
    ) -> OperationReservation:
        async with self.pool.acquire() as connection:
            async with connection.transaction():
                inserted = await connection.fetchval(
                    """
                    INSERT INTO coworking_admin_operations (
                        idempotency_key, actor_id, action, request_fingerprint
                    )
                    VALUES ($1, $2, $3, $4)
                    ON CONFLICT (idempotency_key) DO NOTHING
                    RETURNING TRUE
                    """,
                    idempotency_key,
                    actor_id,
                    action,
                    request_fingerprint,
                )
                if inserted:
                    return "new"
                row = await connection.fetchrow(
                    """
                    SELECT actor_id, action, request_fingerprint, status
                    FROM coworking_admin_operations
                    WHERE idempotency_key = $1
                    FOR UPDATE
                    """,
                    idempotency_key,
                )
        if row is None:
            return "pending"
        if (
            row["actor_id"] != actor_id
            or row["action"] != action
            or row["request_fingerprint"] != request_fingerprint
        ):
            return "conflict"
        return row["status"]

    async def complete(self, idempotency_key: str) -> None:
        await self.pool.execute(
            """
            UPDATE coworking_admin_operations
            SET status = 'completed', completed_at = CURRENT_TIMESTAMP, last_error = NULL
            WHERE idempotency_key = $1 AND status = 'pending'
            """,
            idempotency_key,
        )

    async def fail(self, idempotency_key: str, error: str) -> None:
        await self.pool.execute(
            """
            UPDATE coworking_admin_operations
            SET status = 'failed', last_error = $2
            WHERE idempotency_key = $1 AND status = 'pending'
            """,
            idempotency_key,
            error[:1000],
        )
