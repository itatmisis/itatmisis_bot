from __future__ import annotations

import asyncio
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from pydantic import BaseModel
from starlette.concurrency import run_in_threadpool

from community.analyst import AnalystCounts, PlanCount
from community.access import (
    ResourceScope,
    can_use_club_attribution,
    has_permission,
)
from community.events import (
    EventCreate,
    EventDeletionBlocked,
    EventDetails,
    EventPlanView,
    EventService,
    EventSummary,
    EventUpdate,
    OccurrenceCreate,
    OccurrenceView,
)
from community.notifications import CommunityNotificationService
from community.attendance import AttendanceService
from community.feedback import FeedbackView
from community.participation import ParticipationService
from repositories.community.feedback import PostgresFeedbackRepository
from community.series import SeriesService
from bot.settings import Settings
from utils.links import get_event_application_link, get_event_registration_link
from web.event_plan_exports import event_plans_export
from repositories.community.analyst import AnalystReadRepository
from web.analyst import analyst_projection, event_scope, get_analyst_reads
from web.dependencies import (
    CurrentUser,
    get_attendance_service,
    get_event_service,
    get_feedback_repository,
    get_notification_service,
    get_participation_service,
    get_settings,
    get_series_service,
)
from web.event_report_exports import event_report_export


router = APIRouter(prefix="/api/v1/admin/events", tags=["admin-events"])


class EventRegistrationLink(BaseModel):
    url: str


async def matches_series_attribution(
    *,
    series_id: int | None,
    user_id: int,
    lead_club_id: int | None,
    participating_club_ids: list[int],
    partner_ids: list[int],
    activity_origin: str,
    activity_type_id: int | None,
    semester_id: int | None,
    service: SeriesService,
) -> bool:
    if series_id is None:
        return False
    series = await service.repository.get_series(
        series_id=series_id,
        user_id=user_id,
        include_unpublished=True,
    )
    return bool(
        series
        and lead_club_id == series.attribution.lead_club_id
        and set(participating_club_ids)
        == set(series.attribution.participating_club_ids)
        and set(partner_ids) == set(series.attribution.partner_ids)
        and activity_origin == series.attribution.activity_origin
        and activity_type_id == series.attribution.activity_type_id
        and semester_id == series.attribution.semester_id
    )


async def load_admin_event(
    event_id: int,
    user: CurrentUser,
    event_service: EventService,
    *,
    permission: str,
) -> EventDetails:
    event = await event_service.repository.get_event(
        event_id=event_id,
        user_id=user.id,
        include_unpublished=True,
    )
    if event is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Event not found"
        )
    if not has_permission(
        user,
        permission,
        ResourceScope(
            community_id=event.community_id,
            campaign_id=event.campaign_id,
            series_id=event.series_id,
            event_id=event.id,
            club_id=event.attribution.lead_club_id,
        ),
    ):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Forbidden")
    return event


@router.get("", response_model=list[EventSummary])
async def list_admin_events(
    user: CurrentUser,
    event_service: Annotated[EventService, Depends(get_event_service)],
    community_id: int = 1,
) -> list[EventSummary]:
    events = await event_service.repository.list_admin_events(
        user_id=user.id,
        community_id=community_id,
    )
    community_scope = ResourceScope(community_id=community_id)
    if has_permission(user, "events.read", community_scope):
        return events
    return [
        event
        for event in events
        if has_permission(
            user,
            "events.read",
            ResourceScope(
                community_id=event.community_id,
                campaign_id=event.campaign_id,
                series_id=event.series_id,
                event_id=event.id,
                club_id=event.attribution.lead_club_id,
            ),
        )
    ]


@router.post("", response_model=EventDetails, status_code=status.HTTP_201_CREATED)
async def create_event(
    payload: EventCreate,
    user: CurrentUser,
    event_service: Annotated[EventService, Depends(get_event_service)],
    series_service: Annotated[SeriesService, Depends(get_series_service)],
) -> EventDetails:
    scope = ResourceScope(
        community_id=payload.community_id,
        campaign_id=payload.campaign_id,
        series_id=payload.series_id,
        club_id=payload.lead_club_id,
    )
    if not has_permission(user, "events.write", scope):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Forbidden")
    if payload.series_id is not None and not has_permission(
        user,
        "events.write",
        ResourceScope(
            community_id=payload.community_id,
            series_id=payload.series_id,
        ),
    ):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Forbidden")
    if payload.campaign_id is not None and not has_permission(
        user,
        "events.write",
        ResourceScope(
            community_id=payload.community_id,
            campaign_id=payload.campaign_id,
        ),
    ):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Forbidden")
    club_attribution_allowed = can_use_club_attribution(
        user,
        "events.write",
        community_id=payload.community_id,
        lead_club_id=payload.lead_club_id,
        participating_club_ids=payload.participating_club_ids,
    )
    if not club_attribution_allowed and not await matches_series_attribution(
        series_id=payload.series_id,
        user_id=user.id,
        lead_club_id=payload.lead_club_id,
        participating_club_ids=payload.participating_club_ids,
        partner_ids=payload.partner_ids,
        activity_origin=payload.activity_origin,
        activity_type_id=payload.activity_type_id,
        semester_id=payload.semester_id,
        service=series_service,
    ):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Forbidden")
    try:
        return await event_service.create_event(payload, actor_id=user.id)
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error


@router.get("/{event_id}", response_model=EventDetails)
async def get_admin_event(
    event_id: int,
    user: CurrentUser,
    event_service: Annotated[EventService, Depends(get_event_service)],
) -> EventDetails:
    return await load_admin_event(
        event_id,
        user,
        event_service,
        permission="events.read",
    )


@router.get("/{event_id}/registration-link", response_model=EventRegistrationLink)
async def get_event_registration_link_for_admin(
    event_id: int,
    user: CurrentUser,
    event_service: Annotated[EventService, Depends(get_event_service)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> EventRegistrationLink:
    event = await load_admin_event(
        event_id,
        user,
        event_service,
        permission="events.read",
    )
    url = (
        get_event_application_link(
            settings.bot_name,
            event_id,
            settings.mini_app_short_name,
        )
        if event.application_form
        else get_event_registration_link(settings.bot_name, event_id)
    )
    return EventRegistrationLink(url=url)


@router.get("/{event_id}/feedback", response_model=list[FeedbackView])
async def list_event_feedback(
    event_id: int,
    user: CurrentUser,
    event_service: Annotated[EventService, Depends(get_event_service)],
    feedback_repository: Annotated[
        PostgresFeedbackRepository, Depends(get_feedback_repository)
    ],
) -> list[FeedbackView]:
    event = await event_service.repository.get_event(
        event_id=event_id,
        user_id=user.id,
        include_unpublished=True,
    )
    if event is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Event not found"
        )
    scope = ResourceScope(
        community_id=event.community_id,
        campaign_id=event.campaign_id,
        series_id=event.series_id,
        event_id=event.id,
        club_id=event.attribution.lead_club_id,
    )
    if not any(
        has_permission(user, permission, scope)
        for permission in (
            "applications.manage",
            "attendance.manage",
            "privacy.manage",
        )
    ):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Forbidden")
    return await feedback_repository.list_event(event_id=event_id)


async def load_event_plans(
    event_id: int,
    user: CurrentUser,
    event_service: Annotated[EventService, Depends(get_event_service)],
) -> tuple[EventDetails, list[EventPlanView]]:
    event = await load_admin_event(event_id, user, event_service, permission="events.read")
    scope = ResourceScope(
        community_id=event.community_id, campaign_id=event.campaign_id,
        series_id=event.series_id, event_id=event.id,
        club_id=event.attribution.lead_club_id,
    )
    if not any(has_permission(user, permission, scope) for permission in (
        "applications.manage", "attendance.manage",
    )):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Forbidden")
    return event, await event_service.repository.list_event_plans(event_id=event_id)


@router.get("/{event_id}/plans", response_model=list[EventPlanView] | AnalystCounts[PlanCount])
async def list_event_plans(
    event_id: int,
    user: CurrentUser,
    event_service: Annotated[EventService, Depends(get_event_service)],
    reads: AnalystReadRepository = Depends(get_analyst_reads),
) -> list[EventPlanView] | AnalystCounts[PlanCount]:
    scope = await event_scope(event_id, event_service.repository)
    if not has_permission(user, "events.read", scope):
        raise HTTPException(status_code=403, detail="Forbidden")
    if analyst_projection(user, scope, "applications.manage", "attendance.manage"):
        return await reads.plans(event_id)
    return await event_service.repository.list_event_plans(event_id=event_id)


@router.get("/{event_id}/plans.csv", response_class=Response)
async def event_plans_csv(
    event_id: int,
    user: CurrentUser,
    event_service: Annotated[EventService, Depends(get_event_service)],
    occurrence_id: Annotated[int | None, Query(gt=0)] = None,
    query: Annotated[str | None, Query(max_length=200)] = None,
) -> Response:
    event, plans = await load_event_plans(event_id, user, event_service)
    return await run_in_threadpool(
        event_plans_export,
        event,
        plans,
        file_format="csv",
        occurrence_id=occurrence_id,
        query=query,
    )


@router.get("/{event_id}/plans.xlsx", response_class=Response)
async def event_plans_xlsx(
    event_id: int,
    user: CurrentUser,
    event_service: Annotated[EventService, Depends(get_event_service)],
    occurrence_id: Annotated[int | None, Query(gt=0)] = None,
    query: Annotated[str | None, Query(max_length=200)] = None,
) -> Response:
    event, plans = await load_event_plans(event_id, user, event_service)
    return await run_in_threadpool(
        event_plans_export,
        event,
        plans,
        file_format="xlsx",
        occurrence_id=occurrence_id,
        query=query,
    )


@router.get("/{event_id}/report.xlsx", response_class=Response)
async def event_report_xlsx(
    event_id: int,
    user: CurrentUser,
    event_service: Annotated[EventService, Depends(get_event_service)],
    participation_service: Annotated[
        ParticipationService, Depends(get_participation_service)
    ],
    attendance_service: Annotated[
        AttendanceService, Depends(get_attendance_service)
    ],
    feedback_repository: Annotated[
        PostgresFeedbackRepository, Depends(get_feedback_repository)
    ],
) -> Response:
    event, plans = await load_event_plans(event_id, user, event_service)
    scope = ResourceScope(
        community_id=event.community_id, campaign_id=event.campaign_id,
        series_id=event.series_id, event_id=event.id,
        club_id=event.attribution.lead_club_id,
    )
    # This workbook combines application answers and attendance. Access to
    # either source alone must not grant access to the other source's data.
    if not all(has_permission(user, permission, scope) for permission in (
        "applications.manage", "attendance.manage",
    )):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Forbidden")
    application_task = participation_service.repository.list_event_applications(
        event_id=event_id
    )
    team_task = participation_service.repository.list_event_teams(event_id=event_id)
    feedback_task = feedback_repository.list_event(event_id=event_id)
    applications, teams, feedback, attendance = await asyncio.gather(
        application_task,
        team_task,
        feedback_task,
        attendance_service.repository.list_attendance_for_export(scope="event", resource_id=event_id),
    )
    return await run_in_threadpool(
        event_report_export,
        event,
        applications,
        teams,
        plans,
        attendance,
        feedback,
    )


@router.post(
    "/{event_id}/occurrences",
    response_model=OccurrenceView,
    status_code=status.HTTP_201_CREATED,
)
async def create_occurrence(
    event_id: int,
    payload: OccurrenceCreate,
    user: CurrentUser,
    event_service: Annotated[EventService, Depends(get_event_service)],
    notifications: Annotated[
        CommunityNotificationService, Depends(get_notification_service)
    ],
) -> OccurrenceView:
    event = await load_admin_event(
        event_id,
        user,
        event_service,
        permission="events.write",
    )
    result = await event_service.create_occurrence(
        event_id,
        payload,
        actor_id=user.id,
    )
    if result is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Event not found"
        )
    if event.status == "published" and not event.hidden_from_public:
        await notifications.schedule_event_reminders(event_id, actor_id=user.id)
    return result


@router.patch("/{event_id}", response_model=EventDetails)
async def update_event(
    event_id: int,
    payload: EventUpdate,
    user: CurrentUser,
    event_service: Annotated[EventService, Depends(get_event_service)],
    notifications: Annotated[
        CommunityNotificationService, Depends(get_notification_service)
    ],
    series_service: Annotated[SeriesService, Depends(get_series_service)],
) -> EventDetails:
    scope_values = await event_service.repository.get_event_scope(event_id)
    if scope_values is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Event not found"
        )
    community_id, campaign_id, series_id, lead_club_id = scope_values
    current = await event_service.repository.get_event(
        event_id=event_id,
        user_id=user.id,
        include_unpublished=True,
    )
    if current is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Event not found"
        )
    current_lead = (
        current.attribution.lead_club_id
        if current.attribution.lead_club_id is not None
        else lead_club_id
    )
    resulting_lead = (
        payload.lead_club_id
        if "lead_club_id" in payload.model_fields_set
        else current_lead
    )
    resulting_participants = (
        payload.participating_club_ids
        if payload.participating_club_ids is not None
        else current.attribution.participating_club_ids
    )
    resulting_campaign_id = (
        payload.campaign_id
        if "campaign_id" in payload.model_fields_set
        else current.campaign_id
    )
    resulting_series_id = (
        payload.series_id
        if "series_id" in payload.model_fields_set
        else current.series_id
    )
    if not has_permission(
        user,
        "events.write",
        ResourceScope(
            community_id=community_id,
            campaign_id=campaign_id,
            series_id=series_id,
            event_id=event_id,
            club_id=current_lead,
        ),
    ):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Forbidden")
    if not has_permission(
        user,
        "events.write",
        ResourceScope(
            community_id=community_id,
            campaign_id=resulting_campaign_id,
            series_id=resulting_series_id,
            event_id=event_id,
            club_id=resulting_lead,
        ),
    ):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Forbidden")
    if resulting_series_id != current.series_id:
        if resulting_series_id is not None and not has_permission(
            user,
            "events.write",
            ResourceScope(
                community_id=community_id,
                series_id=resulting_series_id,
            ),
        ):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN, detail="Forbidden"
            )
        if current.series_id is not None and not has_permission(
            user,
            "events.write",
            ResourceScope(
                community_id=community_id,
                series_id=current.series_id,
            ),
        ):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN, detail="Forbidden"
            )
    if resulting_campaign_id != current.campaign_id:
        if resulting_campaign_id is not None and not has_permission(
            user,
            "events.write",
            ResourceScope(
                community_id=community_id,
                campaign_id=resulting_campaign_id,
            ),
        ):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN, detail="Forbidden"
            )
        if current.campaign_id is not None and not has_permission(
            user,
            "events.write",
            ResourceScope(
                community_id=community_id,
                campaign_id=current.campaign_id,
            ),
        ):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN, detail="Forbidden"
            )
    attribution_fields = {
        "lead_club_id",
        "participating_club_ids",
        "partner_ids",
        "activity_origin",
        "activity_type_id",
        "semester_id",
    }
    club_attribution_allowed = can_use_club_attribution(
        user,
        "events.write",
        community_id=community_id,
        lead_club_id=resulting_lead,
        participating_club_ids=resulting_participants,
    )
    if (
        attribution_fields.intersection(payload.model_fields_set)
        and not club_attribution_allowed
        and not await matches_series_attribution(
            series_id=resulting_series_id,
            user_id=user.id,
            lead_club_id=resulting_lead,
            participating_club_ids=resulting_participants,
            partner_ids=(
                payload.partner_ids
                if payload.partner_ids is not None
                else current.attribution.partner_ids
            ),
            activity_origin=(
                payload.activity_origin
                if payload.activity_origin is not None
                else current.attribution.activity_origin
            ),
            activity_type_id=(
                payload.activity_type_id
                if "activity_type_id" in payload.model_fields_set
                else current.attribution.activity_type_id
            ),
            semester_id=(
                payload.semester_id
                if "semester_id" in payload.model_fields_set
                else current.attribution.semester_id
            ),
            service=series_service,
        )
    ):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Forbidden")
    try:
        event = await event_service.update_event(event_id, payload, actor_id=user.id)
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error
    if event is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Event not found"
        )
    visibility_changed = (
        "hidden_from_public" in payload.model_fields_set
        and event.hidden_from_public != current.hidden_from_public
    )
    status_changed = (
        "status" in payload.model_fields_set and event.status != current.status
    )
    if visibility_changed or status_changed:
        if event.hidden_from_public or event.status != "published":
            await notifications.cancel_event_reminders(event.id)
        else:
            await notifications.schedule_event_reminders(
                event.id,
                actor_id=user.id,
            )
    return event


@router.delete("/{event_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_event(
    event_id: int,
    user: CurrentUser,
    event_service: Annotated[EventService, Depends(get_event_service)],
) -> Response:
    await load_admin_event(
        event_id,
        user,
        event_service,
        permission="events.write",
    )
    try:
        deleted = await event_service.delete_event(event_id, actor_id=user.id)
    except EventDeletionBlocked as error:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(error),
        ) from error
    if not deleted:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Event not found",
        )
    return Response(status_code=status.HTTP_204_NO_CONTENT)
