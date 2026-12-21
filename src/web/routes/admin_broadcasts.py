from __future__ import annotations

import re
import secrets
from datetime import UTC, datetime
from typing import Annotated

from aiogram import Bot
from aiogram.exceptions import TelegramAPIError
from fastapi import APIRouter, Depends, Header, HTTPException, Response, status
from pydantic import BaseModel, Field, field_validator, model_validator

from bot.settings import Settings
from bot.telegram_session import telegram_session
from community.analyst import AnalystBroadcastTargets
from community.access import ResourceScope, has_permission
from community.events import EventService
from community.series import SeriesService
from repositories.broadcasts import (
    BroadcastPreview,
    BroadcastRepositoryPostgres,
    BroadcastSummary,
    BroadcastTestGroup,
)
from repositories.broadcasts.postgres import PERSONAL_AUDIENCE, STUDENT_SEGMENT_AUDIENCE
from repositories.subscriptions import CLUB_SUBSCRIPTION_COLUMNS, SUBSCRIPTION_COLUMNS
from services.audit import AdminAuditService
from web.analyst import analyst_projection
from web.dependencies import (
    CurrentUser,
    get_audit_service,
    get_broadcast_repository,
    get_event_service,
    get_series_service,
    get_settings,
)


router = APIRouter(prefix="/api/v1/admin/broadcasts", tags=["admin-broadcasts"])
EVENT_REGISTRANTS_AUDIENCE = "event_registrants"
SERIES_MEMBERS_AUDIENCE = "series_members"
ALLOWED_AUDIENCES = frozenset(
    {
        "all",
        "admins",
        EVENT_REGISTRANTS_AUDIENCE,
        SERIES_MEMBERS_AUDIENCE,
        STUDENT_SEGMENT_AUDIENCE,
        PERSONAL_AUDIENCE,
        *SUBSCRIPTION_COLUMNS,
    }
)


class BroadcastCreate(BaseModel):
    audience: str
    message: str = Field(min_length=1, max_length=4000)
    scheduled_at: datetime | None = None
    send_immediately: bool = False
    disable_notification: bool = False
    preview_id: str = Field(min_length=8, max_length=128)

    @field_validator("audience")
    @classmethod
    def validate_audience(cls, value: str) -> str:
        if value not in ALLOWED_AUDIENCES:
            raise ValueError("unknown broadcast audience")
        return value


def require_permission(user: CurrentUser) -> None:
    if not has_permission(
        user,
        "broadcasts.manage",
        ResourceScope(community_id=1),
    ):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Forbidden")


async def require_audience_permission(
    *,
    user: CurrentUser,
    audience: str,
    filters: dict[str, object],
    event_service: EventService,
    series_service: SeriesService,
) -> None:
    if has_permission(
        user,
        "broadcasts.manage",
        ResourceScope(community_id=1),
    ):
        return
    if audience == EVENT_REGISTRANTS_AUDIENCE:
        event_id = filters.get("event_id")
        if isinstance(event_id, int) and not isinstance(event_id, bool):
            scope = await event_service.repository.get_event_scope(event_id)
            if scope:
                community_id, campaign_id, scoped_series_id, lead_club_id = scope
                if has_permission(
                    user,
                    "course.communicate",
                    ResourceScope(
                        community_id=community_id,
                        campaign_id=campaign_id,
                        series_id=scoped_series_id,
                        event_id=event_id,
                        club_id=lead_club_id,
                    ),
                ):
                    return
    if audience == SERIES_MEMBERS_AUDIENCE:
        target_series_id = filters.get("series_id")
        if isinstance(target_series_id, int) and not isinstance(target_series_id, bool):
            target_community_id = (
                await series_service.repository.get_series_community_id(
                    target_series_id
                )
            )
            if target_community_id is not None and has_permission(
                user,
                "course.communicate",
                ResourceScope(
                    community_id=target_community_id, series_id=target_series_id
                ),
            ):
                return
    raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Forbidden")


class BroadcastPreflightCreate(BaseModel):
    audience: str
    event_id: int | None = Field(default=None, gt=0)
    occurrence_id: int | None = Field(default=None, gt=0)
    series_id: int | None = Field(default=None, gt=0)
    alumni_relevant: bool = False
    attended_only: bool = False
    club_id: int | None = Field(default=None, gt=0)
    legacy_club: str | None = None
    username: str | None = Field(default=None, max_length=33)

    @field_validator("audience")
    @classmethod
    def validate_audience(cls, value: str) -> str:
        if value not in ALLOWED_AUDIENCES:
            raise ValueError("unknown broadcast audience")
        return value

    @model_validator(mode="after")
    def validate_event_scope(self) -> "BroadcastPreflightCreate":
        if self.audience == STUDENT_SEGMENT_AUDIENCE:
            if self.username is not None or self.series_id is not None or self.alumni_relevant or self.attended_only:
                raise ValueError("Несовместимые фильтры")
            if self.legacy_club is not None and (
                self.legacy_club not in CLUB_SUBSCRIPTION_COLUMNS or self.club_id is not None
            ):
                raise ValueError("Выберите один источник подписки")
            if (self.event_id is None) != (self.occurrence_id is None):
                raise ValueError("Выберите мероприятие и его дату")
            if self.club_id is None and self.legacy_club is None and self.event_id is None:
                raise ValueError("Выберите клуб или мероприятие")
            return self
        if self.audience == PERSONAL_AUDIENCE:
            if any(value is not None for value in (
                self.club_id, self.legacy_club, self.event_id, self.occurrence_id, self.series_id
            )) or self.alumni_relevant or self.attended_only:
                raise ValueError("Для личного сообщения укажите только Telegram username")
            username = (self.username or "").strip().removeprefix("@").lower()
            if not re.fullmatch(r"[a-z][a-z0-9_]{3,31}", username, flags=re.ASCII):
                raise ValueError("Укажите корректный Telegram username")
            self.username = username
            return self
        if self.club_id is not None or self.legacy_club is not None or self.username is not None:
            raise ValueError("Эти фильтры не поддерживаются выбранной аудиторией")
        if self.audience == EVENT_REGISTRANTS_AUDIENCE:
            if self.event_id is None or self.occurrence_id is None:
                raise ValueError(
                    "event_id and occurrence_id are required for event registrants"
                )
            if self.series_id is not None:
                raise ValueError("series_id is not supported for event registrants")
        elif self.audience == SERIES_MEMBERS_AUDIENCE:
            if self.series_id is None:
                raise ValueError("series_id is required for course members")
            if self.event_id is not None or self.occurrence_id is not None:
                raise ValueError("event scope is not supported for course members")
        elif (
            self.event_id is not None
            or self.occurrence_id is not None
            or self.series_id is not None
        ):
            raise ValueError("resource scope is not supported for this audience")
        if self.attended_only and self.audience not in {
            EVENT_REGISTRANTS_AUDIENCE,
            SERIES_MEMBERS_AUDIENCE,
        }:
            raise ValueError("attendance filter requires an event or course audience")
        if self.alumni_relevant and self.audience in {
            "admins",
            EVENT_REGISTRANTS_AUDIENCE,
            SERIES_MEMBERS_AUDIENCE,
        }:
            raise ValueError(
                "alumni relevance is only supported for broad member audiences"
            )
        return self


class BroadcastTestCreate(BaseModel):
    message: str = Field(min_length=1, max_length=4000)
    disable_notification: bool = False
    group_id: int | None = Field(default=None, gt=0)


class BroadcastTestGroupCreate(BaseModel):
    title: str = Field(min_length=2, max_length=128)
    user_ids: list[int] = Field(min_length=1, max_length=100)


@router.get("", response_model=list[BroadcastSummary])
async def list_broadcasts(
    user: CurrentUser,
    repository: Annotated[
        BroadcastRepositoryPostgres, Depends(get_broadcast_repository)
    ],
) -> list[BroadcastSummary]:
    require_permission(user)
    return await repository.list_recent()


@router.get("/event/{event_id}", response_model=list[BroadcastSummary])
async def list_event_broadcasts(
    event_id: int,
    user: CurrentUser,
    repository: Annotated[
        BroadcastRepositoryPostgres, Depends(get_broadcast_repository)
    ],
    event_service: Annotated[EventService, Depends(get_event_service)],
) -> list[BroadcastSummary]:
    scope = await event_service.repository.get_event_scope(event_id)
    if scope is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Not found")
    community_id, campaign_id, series_id, lead_club_id = scope
    if not (
        has_permission(user, "broadcasts.manage", ResourceScope(community_id=1))
        or has_permission(
            user,
            "course.communicate",
            ResourceScope(
                community_id=community_id,
                campaign_id=campaign_id,
                series_id=series_id,
                event_id=event_id,
                club_id=lead_club_id,
            ),
        )
    ):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Forbidden")
    return await repository.list_recent_for_event(event_id)


@router.get("/targets")
async def list_student_broadcast_targets(
    user: CurrentUser,
    repository: Annotated[BroadcastRepositoryPostgres, Depends(get_broadcast_repository)],
) -> dict[str, list[dict]]:
    # The target catalog contains clubs and event occurrences, not recipient lists.
    restricted = analyst_projection(user, ResourceScope(community_id=1), "broadcasts.manage")
    targets = await repository.list_student_targets()
    if restricted:
        return AnalystBroadcastTargets.model_validate(targets).model_dump()
    return targets


@router.post("/preflight", response_model=BroadcastPreview)
async def preflight_broadcast(
    payload: BroadcastPreflightCreate,
    user: CurrentUser,
    repository: Annotated[
        BroadcastRepositoryPostgres, Depends(get_broadcast_repository)
    ],
    audit: Annotated[AdminAuditService, Depends(get_audit_service)],
    event_service: Annotated[EventService, Depends(get_event_service)],
    series_service: Annotated[SeriesService, Depends(get_series_service)],
) -> BroadcastPreview:
    filters: dict[str, object] = (
        {
            "event_id": payload.event_id,
            "occurrence_id": payload.occurrence_id,
            "attended_only": payload.attended_only,
        }
        if payload.audience == EVENT_REGISTRANTS_AUDIENCE
        else (
            {
                "series_id": payload.series_id,
                **({"attended_only": True} if payload.attended_only else {}),
            }
            if payload.audience == SERIES_MEMBERS_AUDIENCE
            else {"alumni_relevant": payload.alumni_relevant}
        )
    )
    if payload.audience == STUDENT_SEGMENT_AUDIENCE:
        filters = {
            key: value for key, value in {
                "club_id": payload.club_id, "legacy_club": payload.legacy_club,
                "event_id": payload.event_id, "occurrence_id": payload.occurrence_id,
            }.items() if value is not None
        }
    elif payload.audience == PERSONAL_AUDIENCE:
        filters = {"username": payload.username}
    await require_audience_permission(
        user=user,
        audience=payload.audience,
        filters=filters,
        event_service=event_service,
        series_service=series_service,
    )
    result = await repository.create_preview(
        preview_id=f"preview:{user.id}:{secrets.token_hex(12)}",
        actor_id=user.id,
        audience=payload.audience,
        filters=filters or None,
    )
    await audit.record(
        actor_id=user.id,
        action="broadcast.previewed",
        entity_type="broadcast_preview",
        entity_id=result.id,
        details={
            "audience": result.audience,
            "filters": result.filters,
            "recipient_count": result.recipient_count,
            "excluded_count": result.excluded_count,
        },
    )
    return result


@router.get("/test-groups", response_model=list[BroadcastTestGroup])
async def list_test_groups(
    user: CurrentUser,
    repository: Annotated[
        BroadcastRepositoryPostgres, Depends(get_broadcast_repository)
    ],
    community_id: int = 1,
) -> list[BroadcastTestGroup]:
    require_permission(user)
    return await repository.list_test_groups(community_id=community_id)


@router.post(
    "/test-groups",
    response_model=BroadcastTestGroup,
    status_code=status.HTTP_201_CREATED,
)
async def create_test_group(
    payload: BroadcastTestGroupCreate,
    user: CurrentUser,
    repository: Annotated[
        BroadcastRepositoryPostgres, Depends(get_broadcast_repository)
    ],
    audit: Annotated[AdminAuditService, Depends(get_audit_service)],
    community_id: int = 1,
) -> BroadcastTestGroup:
    require_permission(user)
    try:
        result = await repository.create_test_group(
            community_id=community_id,
            title=payload.title.strip(),
            user_ids=payload.user_ids,
            actor_id=user.id,
        )
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error
    await audit.record(
        actor_id=user.id,
        action="broadcast.test_group_created",
        entity_type="broadcast_test_group",
        entity_id=str(result.id),
        details={"member_count": len(result.member_user_ids)},
    )
    return result


@router.post("/test-self", response_model=BroadcastSummary, status_code=201)
async def test_broadcast_to_self(
    payload: BroadcastTestCreate,
    user: CurrentUser,
    repository: Annotated[
        BroadcastRepositoryPostgres, Depends(get_broadcast_repository)
    ],
    audit: Annotated[AdminAuditService, Depends(get_audit_service)],
) -> BroadcastSummary:
    require_permission(user)
    run_at = datetime.now(UTC)
    if payload.group_id is None:
        recipients = [user.id]
        test_scope = "self"
    else:
        recipients = await repository.test_group_members(
            group_id=payload.group_id,
            community_id=1,
        )
        if not recipients:
            raise HTTPException(status_code=404, detail="Test group not found or empty")
        test_scope = f"group:{payload.group_id}"
    broadcast_id = f"admin-test:{user.id}:{secrets.token_hex(8)}"
    await repository.enqueue_explicit(
        broadcast_id=broadcast_id,
        actor_id=user.id,
        user_ids=recipients,
        message=payload.message,
        run_at=run_at,
        disable_notification=payload.disable_notification,
        is_test=True,
    )
    await audit.record(
        actor_id=user.id,
        action="broadcast.test_queued",
        entity_type="broadcast",
        entity_id=broadcast_id,
        details={"recipient_count": len(recipients), "test_scope": test_scope},
    )
    result = await repository.get_summary(broadcast_id)
    if result is None:
        raise HTTPException(status_code=500, detail="Test broadcast was not persisted")
    return result


@router.post("", response_model=BroadcastSummary, status_code=status.HTTP_201_CREATED)
async def create_broadcast(
    payload: BroadcastCreate,
    user: CurrentUser,
    repository: Annotated[
        BroadcastRepositoryPostgres, Depends(get_broadcast_repository)
    ],
    audit: Annotated[AdminAuditService, Depends(get_audit_service)],
    idempotency_key: Annotated[
        str, Header(alias="Idempotency-Key", min_length=8, max_length=128)
    ],
    event_service: Annotated[EventService, Depends(get_event_service)],
    series_service: Annotated[SeriesService, Depends(get_series_service)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> BroadcastSummary:
    preview_scope = await repository.get_preview_scope(
        preview_id=payload.preview_id,
        actor_id=user.id,
        idempotency_key=idempotency_key,
    )
    if preview_scope is None or preview_scope[0] != payload.audience:
        raise HTTPException(status_code=409, detail="broadcast preview not found")
    await require_audience_permission(
        user=user,
        audience=payload.audience,
        filters=preview_scope[1],
        event_service=event_service,
        series_service=series_service,
    )
    if preview_scope[2] is not None:
        existing = await repository.get_summary(preview_scope[2])
        if existing is None:
            raise HTTPException(status_code=409, detail="broadcast no longer exists")
        return existing
    if payload.send_immediately and payload.scheduled_at is not None:
        raise HTTPException(
            status_code=400,
            detail="choose scheduled_at or send_immediately, not both",
        )
    if not payload.send_immediately and payload.scheduled_at is None:
        raise HTTPException(
            status_code=400,
            detail="scheduled_at is required unless send_immediately=true",
        )
    current_time = datetime.now(UTC)
    run_at = current_time if payload.send_immediately else payload.scheduled_at
    if run_at is None:
        raise HTTPException(status_code=400, detail="scheduled_at is required")
    if run_at.tzinfo is None or run_at.utcoffset() is None:
        raise HTTPException(status_code=400, detail="scheduled_at needs timezone")
    if not payload.send_immediately and run_at <= current_time:
        raise HTTPException(
            status_code=400, detail="scheduled_at must be in the future"
        )
    verified_user_id = None
    if payload.audience == PERSONAL_AUDIENCE:
        if not payload.send_immediately:
            raise HTTPException(status_code=400, detail="Личное сообщение отправляется сразу")
        username = str(preview_scope[1]["username"])
        verified_user_id = await repository.get_personal_recipient(username)
        if verified_user_id is None:
            raise HTTPException(status_code=409, detail="Адресат не найден среди доступных пользователей бота")
        try:
            async with Bot(
                token=settings.bot_token.get_secret_value(),
                session=telegram_session(settings),
            ).context() as bot:
                chat = await bot.get_chat(verified_user_id, request_timeout=8)
        except TelegramAPIError:
            raise HTTPException(
                status_code=409, detail="Telegram не подтвердил личный чат с этим пользователем"
            ) from None
        if chat.type != "private" or (chat.username or "").lower() != username:
            raise HTTPException(status_code=409, detail="Telegram username изменился; проверьте адресата")
    broadcast_id = (
        f"admin:{payload.audience}:{int(run_at.timestamp())}:" f"{secrets.token_hex(4)}"
    )
    try:
        created, actual_broadcast_id = await repository.enqueue_from_preview(
            broadcast_id=broadcast_id,
            preview_id=payload.preview_id,
            idempotency_key=idempotency_key,
            actor_id=user.id,
            audience=payload.audience,
            message=payload.message,
            run_at=run_at,
            disable_notification=payload.disable_notification,
            **({"verified_user_id": verified_user_id} if verified_user_id is not None else {}),
        )
    except ValueError as error:
        raise HTTPException(status_code=409, detail=str(error)) from error
    existing = await repository.get_summary(actual_broadcast_id)
    if existing is None:
        raise HTTPException(status_code=500, detail="broadcast was not persisted")
    if created:
        await audit.record(
            actor_id=user.id,
            action="broadcast.queued",
            entity_type="broadcast",
            entity_id=actual_broadcast_id,
            details={
                "audience": payload.audience,
                "send_immediately": payload.send_immediately,
                "recipient_count": existing.recipient_count,
                "preview_id": payload.preview_id,
            },
        )
    return existing


@router.delete(
    "/{broadcast_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    response_class=Response,
    response_model=None,
)
async def cancel_broadcast(
    broadcast_id: str,
    user: CurrentUser,
    repository: Annotated[
        BroadcastRepositoryPostgres, Depends(get_broadcast_repository)
    ],
    audit: Annotated[AdminAuditService, Depends(get_audit_service)],
    event_service: Annotated[EventService, Depends(get_event_service)],
    series_service: Annotated[SeriesService, Depends(get_series_service)],
) -> None:
    if not has_permission(
        user,
        "broadcasts.manage",
        ResourceScope(community_id=1),
    ):
        broadcast_scope = await repository.get_broadcast_scope(broadcast_id)
        if broadcast_scope is None:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Forbidden",
            )
        await require_audience_permission(
            user=user,
            audience=broadcast_scope[0],
            filters=broadcast_scope[1],
            event_service=event_service,
            series_service=series_service,
        )
    if not await repository.cancel(broadcast_id):
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Not queued")
    await audit.record(
        actor_id=user.id,
        action="broadcast.cancelled",
        entity_type="broadcast",
        entity_id=broadcast_id,
    )
