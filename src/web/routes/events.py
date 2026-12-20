from __future__ import annotations

import hashlib
import json
import re
import secrets
from datetime import datetime
from typing import Annotated, Protocol, runtime_checkable
from urllib.parse import urlsplit, urlunsplit

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response, status
from pydantic import BaseModel

from bot.settings import Settings
from community.auth import WebAuthService
from community.events import EventDetails, EventService, EventSummary, MyActivity, OccurrenceView
from community.notifications import CommunityNotificationService
from repositories.community.registration_confirmations import PostgresRegistrationConfirmations
from utils.links import get_event_mini_app_link
from web.dependencies import (
    CurrentUser, get_auth_service, get_event_service, get_notification_service, get_settings,
    get_registration_confirmations,
)
from web.event_calendar import render_event_calendar


router = APIRouter(prefix="/api/v1", tags=["events"])
CALENDAR_DOWNLOAD_TTL_SECONDS = 300


class PreparedCalendarDownload(BaseModel):
    url: str
    preview_url: str
    filename: str
    expires_in: int = CALENDAR_DOWNLOAD_TTL_SECONDS


def _calendar_download_key(token: str) -> str:
    return "event-calendar:" + hashlib.sha256(token.encode()).hexdigest()


async def _load_calendar_occurrence(
    event_service: EventService, *, event_id: int, occurrence_id: int, user_id: int,
) -> tuple[EventDetails, OccurrenceView]:
    event = await event_service.repository.get_event(event_id=event_id, user_id=user_id)
    if event is None or event.status != "published":
        raise HTTPException(status_code=404, detail="Мероприятие недоступно")
    for occurrence in event.occurrences:
        if occurrence.id == occurrence_id and occurrence.status != "cancelled":
            return event, occurrence
    raise HTTPException(status_code=404, detail="Эта дата недоступна для скачивания")


@router.get("/events", response_model=list[EventSummary])
async def list_events(
    user: CurrentUser,
    event_service: Annotated[EventService, Depends(get_event_service)],
    starts_from: datetime | None = None,
    starts_to: datetime | None = None,
    campaign_id: int | None = Query(default=None, gt=0),
    series_id: int | None = Query(default=None, gt=0),
) -> list[EventSummary]:
    try:
        return await event_service.list_events(
            user_id=user.id,
            starts_from=starts_from,
            starts_to=starts_to,
            campaign_id=campaign_id,
            series_id=series_id,
        )
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error


@router.get("/events/{event_id}", response_model=EventDetails)
async def get_event(
    event_id: int,
    user: CurrentUser,
    event_service: Annotated[EventService, Depends(get_event_service)],
    confirmations: Annotated[PostgresRegistrationConfirmations, Depends(get_registration_confirmations)],
) -> EventDetails:
    event = await event_service.repository.get_event(event_id=event_id, user_id=user.id)
    if event is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Event not found"
        )
    if event.participation_policy != "open" and (event.capacity is not None or event.approval_required):
        pending = await confirmations.awaiting_response_user_ids(event_id, user_id=user.id)
        event.awaiting_confirmation_response = user.id in pending
    return event


@router.post(
    "/events/{event_id}/occurrences/{occurrence_id}/calendar",
    response_model=PreparedCalendarDownload,
)
async def prepare_calendar_download(
    event_id: int,
    occurrence_id: int,
    request: Request,
    response: Response,
    user: CurrentUser,
    event_service: Annotated[EventService, Depends(get_event_service)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> PreparedCalendarDownload:
    await _load_calendar_occurrence(
        event_service, event_id=event_id, occurrence_id=occurrence_id, user_id=user.id,
    )
    # Telegram's native downloader cannot send Mini App session headers.
    token = secrets.token_urlsafe(32)
    await request.app.state.redis.set(
        _calendar_download_key(token),
        json.dumps([user.id, event_id, occurrence_id]),
        ex=CALENDAR_DOWNLOAD_TTL_SECONDS,
    )
    public = urlsplit(settings.mini_app_url)
    base_path = public.path.rstrip("/").rsplit("/", 1)[0]
    path = f"{base_path}/api/v1/public/event-calendar/{token}"
    response.headers["Cache-Control"] = "no-store"
    return PreparedCalendarDownload(
        url=urlunsplit((public.scheme, public.netloc, path, "", "")),
        preview_url=urlunsplit((public.scheme, public.netloc, f"{path}/event.ics", "", "")),
        filename=f"itam-event-{occurrence_id}.ics",
    )


@router.api_route(
    "/public/event-calendar/{token}/event.ics",
    methods=["GET", "HEAD"],
    response_class=Response,
    include_in_schema=False,
)
@router.get("/public/event-calendar/{token}", response_class=Response)
@router.head("/public/event-calendar/{token}", response_class=Response, include_in_schema=False)
async def download_event_calendar(
    token: str,
    request: Request,
    auth_service: Annotated[WebAuthService, Depends(get_auth_service)],
    event_service: Annotated[EventService, Depends(get_event_service)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> Response:
    if not re.fullmatch(r"[A-Za-z0-9_-]{43}", token):
        raise HTTPException(status_code=404, detail="Файл не найден")
    cached = await request.app.state.redis.get(_calendar_download_key(token))
    if cached is None:
        raise HTTPException(status_code=410, detail="Срок ссылки истёк. Скачайте файл ещё раз.")
    user_id, event_id, occurrence_id = json.loads(cached)
    user = await auth_service.resolve_user(user_id)
    if user is None or not user.personal_data_consent.accepted:
        raise HTTPException(status_code=403, detail="Нет доступа к файлу")
    event, occurrence = await _load_calendar_occurrence(
        event_service, event_id=event_id, occurrence_id=occurrence_id, user_id=user.id,
    )
    event_url = get_event_mini_app_link(settings.bot_name, event.id, settings.mini_app_short_name)
    content = render_event_calendar(
        title=event.title,
        occurrence=occurrence,
        event_url=event_url,
        uid_domain=urlsplit(settings.mini_app_url).hostname or "itatmisis.ru",
    )
    disposition = "inline" if request.url.path.endswith("/event.ics") else "attachment"
    return Response(
        content=content,
        media_type="text/calendar",
        headers={
            "Content-Disposition": f'{disposition}; filename="itam-event-{occurrence.id}.ics"',
            "Cache-Control": "no-store",
            "X-Content-Type-Options": "nosniff",
            "Referrer-Policy": "no-referrer",
            "Access-Control-Allow-Origin": "https://web.telegram.org",
        },
    )


@router.put(
    "/occurrences/{occurrence_id}/plan",
    status_code=status.HTTP_204_NO_CONTENT,
    response_class=Response,
    response_model=None,
)
async def add_plan(
    occurrence_id: int,
    user: CurrentUser,
    event_service: Annotated[EventService, Depends(get_event_service)],
    notifications: Annotated[
        CommunityNotificationService, Depends(get_notification_service)
    ],
) -> None:
    exists = await event_service.set_plan(occurrence_id, user_id=user.id, planned=True)
    if not exists:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Occurrence not found"
        )
    await notifications.schedule_user_reminders(occurrence_id, user.id)


@router.delete(
    "/occurrences/{occurrence_id}/plan",
    status_code=status.HTTP_204_NO_CONTENT,
    response_class=Response,
    response_model=None,
)
async def remove_plan(
    occurrence_id: int,
    user: CurrentUser,
    event_service: Annotated[EventService, Depends(get_event_service)],
    notifications: Annotated[
        CommunityNotificationService, Depends(get_notification_service)
    ],
) -> None:
    await event_service.set_plan(occurrence_id, user_id=user.id, planned=False)
    await notifications.sync_user_reminders(occurrence_id, user.id)


@runtime_checkable
class _AppealOccurrencesRepository(Protocol):
    async def list_past_appeal_occurrences(
        self,
        *,
        user_id: int,
        days: int = 60,
        limit: int = 100,
    ) -> list[EventSummary]: ...


@router.get("/me/activity", response_model=MyActivity)
async def my_activity(
    user: CurrentUser,
    event_service: Annotated[EventService, Depends(get_event_service)],
) -> MyActivity:
    return await event_service.repository.get_my_activity(user_id=user.id)


@router.get("/me/appeal-occurrences", response_model=list[EventSummary])
async def my_appeal_occurrences(
    user: CurrentUser,
    event_service: Annotated[EventService, Depends(get_event_service)],
    days: int = Query(default=60, ge=1, le=180),
) -> list[EventSummary]:
    repository = event_service.repository
    if not isinstance(repository, _AppealOccurrencesRepository):
        return []
    return await repository.list_past_appeal_occurrences(
        user_id=user.id,
        days=days,
    )
