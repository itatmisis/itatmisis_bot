from __future__ import annotations

import json
from datetime import datetime
from typing import Any

import asyncpg

from .models import ScheduledJob


class ScheduledJobRepositoryPostgres:
    """Persistent PostgreSQL queue for scheduled bot work."""

    def __init__(self, pool: asyncpg.Pool) -> None:
        self.pool = pool

    async def schedule(
        self,
        job_id: str,
        kind: str,
        run_at: datetime,
        payload: dict[str, Any],
    ) -> None:
        await self.pool.execute(
            """
            INSERT INTO scheduled_jobs (id, kind, run_at, payload)
            VALUES ($1, $2, $3, $4::jsonb)
            ON CONFLICT (id) DO UPDATE SET
                kind = EXCLUDED.kind,
                run_at = EXCLUDED.run_at,
                payload = EXCLUDED.payload,
                status = 'pending',
                attempts = 0,
                locked_at = NULL,
                last_error = NULL,
                updated_at = CURRENT_TIMESTAMP
            """,
            job_id,
            kind,
            run_at,
            json.dumps(payload),
        )

    async def cancel(self, job_id: str) -> bool:
        result = await self.pool.execute(
            "DELETE FROM scheduled_jobs WHERE id = $1 AND status = 'pending'",
            job_id,
        )
        return result == "DELETE 1"

    async def list_pending(self, prefix: str) -> dict[str, datetime]:
        rows = await self.pool.fetch(
            """
            SELECT id, run_at
            FROM scheduled_jobs
            WHERE status = 'pending' AND id LIKE $1
            ORDER BY run_at
            """,
            f"{prefix}%",
        )
        return {row["id"]: row["run_at"] for row in rows}

    async def claim_due(
        self, limit: int = 20, stale_after_seconds: float = 120.0
    ) -> list[ScheduledJob]:
        async with self.pool.acquire() as connection:
            async with connection.transaction():
                rows = await connection.fetch(
                    """
                    WITH candidates AS (
                        SELECT id
                        FROM scheduled_jobs
                        WHERE
                            (status = 'pending' AND run_at <= CURRENT_TIMESTAMP)
                            OR (
                                status = 'running'
                                AND locked_at < CURRENT_TIMESTAMP
                                    - ($2 * INTERVAL '1 second')
                            )
                        ORDER BY run_at
                        FOR UPDATE SKIP LOCKED
                        LIMIT $1
                    )
                    UPDATE scheduled_jobs AS jobs
                    SET
                        status = 'running',
                        locked_at = CURRENT_TIMESTAMP,
                        attempts = attempts + 1,
                        updated_at = CURRENT_TIMESTAMP
                    FROM candidates
                    WHERE jobs.id = candidates.id
                    RETURNING
                        jobs.id,
                        jobs.kind,
                        jobs.run_at,
                        jobs.payload,
                        jobs.attempts
                    """,
                    limit,
                    stale_after_seconds,
                )
        return [
            ScheduledJob(
                id=row["id"],
                kind=row["kind"],
                run_at=row["run_at"],
                payload=json.loads(row["payload"]),
                attempts=row["attempts"],
            )
            for row in rows
        ]

    async def touch_lease(self, job_id: str) -> bool:
        result = await self.pool.execute(
            """
            UPDATE scheduled_jobs
            SET
                locked_at = CURRENT_TIMESTAMP,
                updated_at = CURRENT_TIMESTAMP
            WHERE id = $1 AND status = 'running'
            """,
            job_id,
        )
        return result == "UPDATE 1"

    async def complete(self, job_id: str) -> None:
        await self.pool.execute("DELETE FROM scheduled_jobs WHERE id = $1", job_id)

    async def retry_or_fail(
        self,
        job_id: str,
        error: str,
        attempts: int,
        max_attempts: int,
        retry_delay_seconds: float,
    ) -> None:
        if attempts >= max_attempts:
            await self.pool.execute(
                """
                UPDATE scheduled_jobs
                SET
                    status = 'failed',
                    locked_at = NULL,
                    last_error = $2,
                    updated_at = CURRENT_TIMESTAMP
                WHERE id = $1
                """,
                job_id,
                error[:2000],
            )
            return

        await self.pool.execute(
            """
            UPDATE scheduled_jobs
            SET
                status = 'pending',
                run_at = CURRENT_TIMESTAMP + ($3 * INTERVAL '1 second'),
                locked_at = NULL,
                last_error = $2,
                updated_at = CURRENT_TIMESTAMP
            WHERE id = $1
            """,
            job_id,
            error[:2000],
            retry_delay_seconds,
        )
