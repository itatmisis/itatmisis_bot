from __future__ import annotations

from typing import Any, Protocol


class AuditWriter(Protocol):
    async def record(
        self,
        *,
        actor_id: int | None,
        action: str,
        entity_type: str,
        entity_id: str | None = None,
        details: dict[str, Any] | None = None,
    ) -> int:
        ...


class AdminAuditService:
    def __init__(self, repository: AuditWriter) -> None:
        self.repository = repository

    async def record(
        self,
        *,
        actor_id: int | None,
        action: str,
        entity_type: str,
        entity_id: str | None = None,
        details: dict[str, Any] | None = None,
    ) -> int:
        return await self.repository.record(
            actor_id=actor_id,
            action=action,
            entity_type=entity_type,
            entity_id=entity_id,
            details=details,
        )
