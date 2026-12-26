"""Typed branch between the existing operational view and a scoped analyst projection."""

from __future__ import annotations

from typing import Protocol

from fastapi import HTTPException, Request

from community.access import ResourceScope, has_permission
from community.models import AuthenticatedUser
from repositories.community.analyst import AnalystReadRepository


def get_analyst_reads(request: Request) -> AnalystReadRepository:
    return AnalystReadRepository(request.app.state.pool)


def analyst_projection(
    user: AuthenticatedUser,
    scope: ResourceScope,
    *operational_permissions: str,
) -> bool:
    if any(
        has_permission(user, permission, scope)
        for permission in operational_permissions
    ):
        return False
    if has_permission(user, "audit.read", scope):
        return True
    raise HTTPException(status_code=403, detail="Forbidden")


class EventScopeReader(Protocol):
    async def get_event_scope(
        self, event_id: int
    ) -> tuple[int, int | None, int | None, int | None] | None: ...


async def event_scope(event_id: int, repository: EventScopeReader) -> ResourceScope:
    values = await repository.get_event_scope(event_id)
    if values is None:
        raise HTTPException(status_code=404, detail="Event not found")
    community, campaign, series, club = values
    return ResourceScope(
        community_id=community,
        campaign_id=campaign,
        series_id=series,
        event_id=event_id,
        club_id=club,
    )
