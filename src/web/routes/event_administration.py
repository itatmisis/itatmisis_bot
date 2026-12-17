from __future__ import annotations

import base64
import hashlib
import json
import re
import secrets
from typing import Annotated, Literal
from uuid import UUID
from urllib.parse import urlsplit, urlunsplit
from urllib.parse import urlencode

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field
from starlette.concurrency import run_in_threadpool

from bot.settings import Settings
from community.access import ResourceScope, has_permission
from community.auth import WebAuthService
from community.events import EventService
from community.participation import Application, ParticipationError
from community.registration_confirmations import ConfirmationOverview, confirmation_broadcast_id
from repositories.community.registration_confirmations import PostgresRegistrationConfirmations
from services.audit import AdminAuditService
from repositories.community import PostgresAchievementRepository
from repositories.community.event_administration import (
    PostgresEventAdministrationRepository,
)
from web.dependencies import (
    CurrentUser,
    get_auth_service,
    get_audit_service,
    get_event_service,
    get_settings,
    get_achievement_repository,
)
from web.routes.admin_events import load_admin_event
from web.routes.admin_participation import application_workbook_response


router = APIRouter(prefix="/api/v1", tags=["event-administration"])
TTL = 300


def key(kind: str, token: str) -> str:
    return f"event-admin-{kind}:" + hashlib.sha256(token.encode()).hexdigest()


async def access(event_id, user, events, *, export=False, award=False):
    event = await load_admin_event(event_id, user, events, permission="events.read")
    scope = ResourceScope(
        community_id=event.community_id,
        campaign_id=event.campaign_id,
        series_id=event.series_id,
        event_id=event.id,
        club_id=event.attribution.lead_club_id,
    )
    if export and not any(
        has_permission(user, p, scope) for p in ("events.write", "applications.manage")
    ):
        raise HTTPException(
            status_code=403, detail="Нет доступа к регистрациям мероприятия"
        )
    if award and not has_permission(
        user, "points.manage", ResourceScope(community_id=event.community_id)
    ):
        raise HTTPException(status_code=403, detail="Нет доступа к выдаче ачивок")
    return event


class ConfirmationRequest(BaseModel):
    request_id: UUID
    expected_recipients: int = Field(gt=0)


async def require_confirmation_access(event_id: int, user: CurrentUser, events: EventService) -> None:
    await load_admin_event(event_id, user, events, permission="applications.manage")


@router.get(
    "/admin/events/{event_id}/registration-confirmation", response_model=ConfirmationOverview,
)
async def registration_confirmation_overview(
    event_id: int,
    response: Response,
    user: CurrentUser,
    events: Annotated[EventService, Depends(get_event_service)],
    achievements: Annotated[PostgresAchievementRepository, Depends(get_achievement_repository)],
):
    await require_confirmation_access(event_id, user, events)
    response.headers["Cache-Control"] = "no-store"
    return await PostgresRegistrationConfirmations(achievements.pool).overview(event_id)


@router.post(
    "/admin/events/{event_id}/registration-confirmation",
    response_model=ConfirmationOverview,
    status_code=202,
)
async def send_registration_confirmation(
    event_id: int,
    payload: ConfirmationRequest,
    user: CurrentUser,
    events: Annotated[EventService, Depends(get_event_service)],
    achievements: Annotated[PostgresAchievementRepository, Depends(get_achievement_repository)],
    settings: Annotated[Settings, Depends(get_settings)],
    audit: Annotated[AdminAuditService, Depends(get_audit_service)],
):
    await require_confirmation_access(event_id, user, events)
    try:
        result, queued = await PostgresRegistrationConfirmations(achievements.pool).enqueue(
            event_id=event_id, actor_id=user.id, request_id=payload.request_id,
            expected_recipients=payload.expected_recipients, timezone_name=settings.app_timezone
        )
    except ParticipationError as error:
        raise HTTPException(status_code=409, detail=str(error)) from error
    if queued:
        latest = result.latest
        assert latest is not None
        await audit.record(
            actor_id=user.id,
            action="event.registration_confirmation_requested",
            entity_type="event",
            entity_id=str(event_id),
            details={"broadcast_id": confirmation_broadcast_id(payload.request_id),
                     "recipient_count": latest.recipient_count},
        )
    return result


class RegistrationSummary(BaseModel):
    event_id: int
    total: int
    approved: int
    submitted: int
    waitlisted: int
    teams: int
    confirmed_participation: int
    declined_participation: int


class PreparedExport(BaseModel):
    url: str
    filename: str
    expires_in: int = TTL
    summary: RegistrationSummary


def registration_summary(
    event_id: int,
    people: list[Application],
    *,
    confirmed_participation: int,
    declined_participation: int,
) -> RegistrationSummary:
    return RegistrationSummary(
        event_id=event_id,
        total=len(people),
        confirmed_participation=confirmed_participation,
        declined_participation=declined_participation,
        teams=len({p.team_id for p in people if p.team_id is not None}),
        **{
            s: sum(p.status == s for p in people)
            for s in ("approved", "submitted", "waitlisted")
        },
    )


@router.get("/admin/events/{event_id}/feedback-link")
async def event_feedback_link(
    event_id: int,
    user: CurrentUser,
    events: Annotated[EventService, Depends(get_event_service)],
    settings: Annotated[Settings, Depends(get_settings)],
):
    await access(event_id, user, events)
    if settings.mini_app_short_name:
        url = f'https://t.me/{settings.bot_name.lstrip("@").strip()}/{settings.mini_app_short_name}?startapp=feedback_{event_id}'
    else:
        public = urlsplit(settings.mini_app_url)
        url = urlunsplit(
            (
                public.scheme,
                public.netloc,
                public.path,
                urlencode({"feedback_event": event_id}),
                "",
            )
        )
    return {"url": url}


@router.get(
    "/admin/events/{event_id}/registrations", response_model=RegistrationSummary
)
async def registrations_summary(
    event_id: int,
    response: Response,
    user: CurrentUser,
    events: Annotated[EventService, Depends(get_event_service)],
    achievements: Annotated[
        PostgresAchievementRepository, Depends(get_achievement_repository)
    ],
):
    await access(event_id, user, events, export=True)
    repository = PostgresEventAdministrationRepository(achievements.pool)
    people = await repository.registrations(event_id)
    confirmed, declined = await repository.registration_confirmation_counts(event_id)
    response.headers["Cache-Control"] = "no-store"
    return registration_summary(
        event_id, people,
        confirmed_participation=confirmed, declined_participation=declined,
    )


@router.post(
    "/admin/events/{event_id}/registration-export", response_model=PreparedExport
)
async def prepare_registration_export(
    event_id: int,
    request: Request,
    response: Response,
    user: CurrentUser,
    events: Annotated[EventService, Depends(get_event_service)],
    achievements: Annotated[
        PostgresAchievementRepository, Depends(get_achievement_repository)
    ],
    settings: Annotated[Settings, Depends(get_settings)],
):
    await access(event_id, user, events, export=True)
    repository = PostgresEventAdministrationRepository(achievements.pool)
    people = await repository.registrations(event_id)
    confirmed, declined = await repository.registration_confirmation_counts(event_id)
    filename = f"itam-event-{event_id}-registrations.xlsx"
    document = await run_in_threadpool(
        application_workbook_response, people, event_id, registrations=True
    )
    token = secrets.token_urlsafe(32)
    await request.app.state.redis.set(
        key("export", token),
        json.dumps(
            {
                "user_id": user.id,
                "event_id": event_id,
                "content": base64.b64encode(document.body).decode(),
                "headers": dict(document.headers),
            }
        ),
        ex=TTL,
    )
    public = urlsplit(settings.mini_app_url)
    prefix = public.path.rstrip("/").rsplit("/", 1)[0]
    url = urlunsplit(
        (
            public.scheme,
            public.netloc,
            f"{prefix}/api/v1/public/event-registration-exports/{token}",
            "",
            "",
        )
    )
    response.headers["Cache-Control"] = "no-store"
    return PreparedExport(
        url=url,
        filename=filename,
        summary=registration_summary(
            event_id, people,
            confirmed_participation=confirmed, declined_participation=declined,
        ),
    )


@router.get("/public/event-registration-exports/{token}", response_class=Response)
@router.head(
    "/public/event-registration-exports/{token}",
    response_class=Response,
    include_in_schema=False,
)
async def download_registration_export(
    token: str,
    request: Request,
    auth: Annotated[WebAuthService, Depends(get_auth_service)],
    events: Annotated[EventService, Depends(get_event_service)],
):
    if not re.fullmatch(r"[A-Za-z0-9_-]{43}", token):
        raise HTTPException(status_code=404, detail="Файл не найден")
    cached = await request.app.state.redis.get(key("export", token))
    if cached is None:
        raise HTTPException(
            status_code=410, detail="Срок ссылки истёк. Скачайте регистрации ещё раз."
        )
    document = json.loads(cached)
    user = await auth.resolve_user(document["user_id"])
    if not user or not user.personal_data_consent.accepted:
        raise HTTPException(status_code=403, detail="Нет доступа к файлу")
    await access(document["event_id"], user, events, export=True)
    return Response(
        content=base64.b64decode(document["content"]), headers=document["headers"]
    )


class AwardSelection(BaseModel):
    achievement_id: int = Field(gt=0)
    audience: Literal["registered", "attended", "feedback"]
    reason: str = Field(min_length=2, max_length=2000)


class AwardConfirmation(BaseModel):
    preview_id: str = Field(pattern=r"^[A-Za-z0-9_-]{43}$")


async def award_access(event_id, user, events, achievements, selection):
    event = await access(event_id, user, events, award=True)
    definition = await achievements.get(selection.achievement_id)
    if (
        not definition
        or definition.community_id != event.community_id
        or definition.status != "published"
    ):
        raise HTTPException(
            status_code=409, detail="Выберите опубликованную ачивку этого сообщества"
        )
    if definition.has_levels and not any(
        level.level == 1 for level in definition.levels
    ):
        raise HTTPException(
            status_code=409, detail="У ачивки не настроен первый уровень"
        )
    if not selection.reason.strip():
        raise HTTPException(status_code=422, detail="Укажите причину выдачи")


@router.post("/admin/events/{event_id}/achievement-preview")
async def preview_event_award(
    event_id: int,
    payload: AwardSelection,
    request: Request,
    response: Response,
    user: CurrentUser,
    events: Annotated[EventService, Depends(get_event_service)],
    achievements: Annotated[
        PostgresAchievementRepository, Depends(get_achievement_repository)
    ],
):
    await award_access(event_id, user, events, achievements, payload)
    preview = await PostgresEventAdministrationRepository(
        achievements.pool
    ).award_preview(event_id, payload.achievement_id, payload.audience)
    token = secrets.token_urlsafe(32)
    await request.app.state.redis.set(
        key("award", token),
        json.dumps(
            {
                "user_id": user.id,
                "event_id": event_id,
                "selection": payload.model_dump(),
                **preview,
            }
        ),
        ex=TTL,
    )
    response.headers["Cache-Control"] = "no-store"
    return {
        "preview_id": token,
        "recipient_count": preview["recipient_count"],
        "already_awarded": preview["already_awarded"],
        "to_award": preview["to_award"],
        "expires_in": TTL,
    }


@router.post("/admin/events/{event_id}/achievement-awards")
async def confirm_event_award(
    event_id: int,
    payload: AwardConfirmation,
    request: Request,
    response: Response,
    user: CurrentUser,
    events: Annotated[EventService, Depends(get_event_service)],
    achievements: Annotated[
        PostgresAchievementRepository, Depends(get_achievement_repository)
    ],
):
    cached = await request.app.state.redis.get(key("award", payload.preview_id))
    if cached is None:
        raise HTTPException(
            status_code=410, detail="Предпросмотр истёк. Проверьте получателей ещё раз."
        )
    preview = json.loads(cached)
    if preview["user_id"] != user.id or preview["event_id"] != event_id:
        raise HTTPException(status_code=403, detail="Нет доступа к этому предпросмотру")
    selection = AwardSelection.model_validate(preview["selection"])
    await award_access(event_id, user, events, achievements, selection)
    if "award_user_ids" not in preview:
        raise HTTPException(status_code=409, detail="Проверьте получателей ещё раз.")
    try:
        result = await PostgresEventAdministrationRepository(achievements.pool).award(
            event_id=event_id,
            achievement_id=selection.achievement_id,
            audience=selection.audience,
            expected_users=preview["user_ids"],
            expected_award_users=preview["award_user_ids"],
            actor_id=user.id,
            reason=selection.reason.strip(),
        )
    except ValueError as error:
        raise HTTPException(status_code=409, detail=str(error)) from error
    response.headers["Cache-Control"] = "no-store"
    return result
