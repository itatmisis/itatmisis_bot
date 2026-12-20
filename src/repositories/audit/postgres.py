from __future__ import annotations

import json
from typing import Any

import asyncpg


class AdminAuditRepositoryPostgres:
    """Append-only audit trail for privileged actions."""

    def __init__(self, pool: asyncpg.Pool) -> None:
        self.pool = pool

    async def record(
        self,
        *,
        actor_id: int | None,
        action: str,
        entity_type: str,
        entity_id: str | None = None,
        details: dict[str, Any] | None = None,
    ) -> int:
        return await self.pool.fetchval(
            """
            INSERT INTO admin_audit_log (
                actor_id,
                action,
                entity_type,
                entity_id,
                details
            )
            VALUES ($1, $2, $3, $4, $5::jsonb)
            RETURNING id
            """,
            actor_id,
            action,
            entity_type,
            entity_id,
            json.dumps(details or {}),
        )
