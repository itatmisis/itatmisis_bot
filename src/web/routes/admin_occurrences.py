from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status

from community.access import ResourceScope, has_permission
from community.events import EventService, OccurrenceUpdate, OccurrenceView
from community.notifications import CommunityNotificationService
from web.dependencies import CurrentUser, get_event_service, get_notification_service


router = APIRouter(prefix="/api/v1/admin/occurrences", tags=["admin-occurrences"])


@router.patch("/{occurrence_id}", response_model=OccurrenceView)
async def update_occurrence(
    occurrence_id: int,
    payload: OccurrenceUpdate,
    user: CurrentUser,
    service: Annotated[EventService, Depends(get_event_service)],
    notifications: Annotated[
        CommunityNotificationService, Depends(get_notification_service)
    ],
    notify_subscribers: bool = True,
) -> OccurrenceView:
    values = await service.repository.get_occurrence_scope(occurrence_id)
    if values is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Occurrence not found"
        )
    community_id, event_id, campaign_id, series_id, lead_club_id = values
    if not has_permission(
        user,
        "events.write",
        ResourceScope(
            community_id=community_id,
            campaign_id=campaign_id,
            series_id=series_id,
            event_id=event_id,
            club_id=lead_club_id,
        ),
    ):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Forbidden")
    try:
        result = await service.update_occurrence(
            occurrence_id, payload, actor_id=user.id
        )
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error
    if result is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Occurrence not found"
        )
    if notify_subscribers:
        await notifications.notify_occurrence_changed(
            occurrence_id,
            actor_id=user.id,
        )
    else:
        await notifications.reschedule_occurrence_reminders(
            occurrence_id,
            actor_id=user.id,
        )
    return result
