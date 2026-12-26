from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Response, status
from pydantic import BaseModel

from bot.settings import Settings
from community.events import EventService
from community.participation import (
    Application,
    ApplicationCreate,
    ParticipationError,
    ParticipationService,
    Team,
    TeamCreate,
)
from community.tracking_outcomes import application_withdrawn
from community.notifications import CommunityNotificationService
from web.dependencies import (
    CurrentUser,
    TrackOutcome,
    get_event_service,
    get_notification_service,
    get_participation_service,
    get_settings,
)


router = APIRouter(prefix="/api/v1", tags=["participation"])


class ApplicationTeamOption(BaseModel):
    value: str
    label: str


class ApplicationFormOptions(BaseModel):
    teams: list[ApplicationTeamOption]


@router.get(
    "/events/{event_id}/application-form-options",
    response_model=ApplicationFormOptions,
)
async def application_form_options(
    event_id: int,
    user: CurrentUser,
    event_service: Annotated[EventService, Depends(get_event_service)],
    participation: Annotated[
        ParticipationService,
        Depends(get_participation_service),
    ],
) -> ApplicationFormOptions:
    event = await event_service.repository.get_event(
        event_id=event_id,
        user_id=user.id,
    )
    if event is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Event not found",
        )
    teams = await participation.repository.list_event_teams(event_id=event_id)
    return ApplicationFormOptions(
        teams=[
            ApplicationTeamOption(value=team.name, label=team.name)
            for team in teams
            if team.status not in {"rejected", "withdrawn"}
        ]
    )


@router.post(
    "/events/{event_id}/applications",
    response_model=Application,
    status_code=status.HTTP_201_CREATED,
)
async def apply_individual(
    event_id: int,
    payload: ApplicationCreate,
    user: CurrentUser,
    service: Annotated[ParticipationService, Depends(get_participation_service)],
    settings: Annotated[Settings, Depends(get_settings)],
    notifications: Annotated[
        CommunityNotificationService, Depends(get_notification_service)
    ],
) -> Application:
    if not settings.feature_limited_applications_enabled:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Disabled")
    try:
        application = await service.apply_individual(event_id, payload, user_id=user.id)
        if application.status == "approved":
            await notifications.schedule_event_reminders(event_id)
        return application
    except ParticipationError as error:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail=str(error)
        ) from error


class TeamApplicationResponse(Team):
    application: Application


@router.post(
    "/events/{event_id}/teams",
    response_model=TeamApplicationResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_team(
    event_id: int,
    payload: TeamCreate,
    user: CurrentUser,
    service: Annotated[ParticipationService, Depends(get_participation_service)],
    settings: Annotated[Settings, Depends(get_settings)],
    notifications: Annotated[
        CommunityNotificationService, Depends(get_notification_service)
    ],
) -> TeamApplicationResponse:
    if not settings.feature_limited_applications_enabled:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Disabled")
    try:
        team, application = await service.create_team(
            event_id, payload, user_id=user.id
        )
    except ParticipationError as error:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail=str(error)
        ) from error
    if application.status == "approved":
        await notifications.schedule_event_reminders(event_id)
    return TeamApplicationResponse(**team.model_dump(), application=application)


@router.get("/me/applications", response_model=list[Application])
async def my_applications(
    user: CurrentUser,
    service: Annotated[ParticipationService, Depends(get_participation_service)],
) -> list[Application]:
    return await service.repository.list_user_applications(user_id=user.id)


@router.patch(
    "/me/applications/{application_id}",
    response_model=Application,
)
async def update_my_application(
    application_id: int,
    payload: ApplicationCreate,
    user: CurrentUser,
    service: Annotated[ParticipationService, Depends(get_participation_service)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> Application:
    if not settings.feature_limited_applications_enabled:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Disabled")
    try:
        return await service.update_application(
            application_id,
            payload,
            user_id=user.id,
        )
    except ParticipationError as error:
        code = (
            status.HTTP_404_NOT_FOUND
            if str(error) == "Заявка не найдена"
            else status.HTTP_409_CONFLICT
        )
        raise HTTPException(status_code=code, detail=str(error)) from error


@router.delete(
    "/applications/{application_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    response_class=Response,
    response_model=None,
)
async def withdraw(
    application_id: int,
    user: CurrentUser,
    track_outcome: TrackOutcome,
    service: Annotated[ParticipationService, Depends(get_participation_service)],
    notifications: Annotated[
        CommunityNotificationService, Depends(get_notification_service)
    ],
) -> None:
    withdrawn = await service.repository.withdraw(
        application_id=application_id, user_id=user.id
    )
    if withdrawn is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Заявка не найдена или её уже нельзя отозвать",
        )
    application_withdrawn(track_outcome, user.id, withdrawn, "mini_app")
    await notifications.sync_event_reminders(withdrawn.event_id, withdrawn.recipients)
