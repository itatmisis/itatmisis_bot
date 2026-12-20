from __future__ import annotations

import hashlib
import json
from datetime import datetime, time, timedelta
from math import ceil
from html import escape
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Header, HTTPException, status
from pydantic import BaseModel, Field, model_validator

from community.access import ResourceScope, has_permission
from repositories.coworking import CoworkingOperationRepositoryPostgres
from repositories.coworking.models import CoworkingStatus
from repositories.users.models import TelegramUser
from services.coworking import CoworkingService, InvalidCoworkingDuration
from utils.links import get_user_mention
from web.dependencies import (
    CurrentUser,
    get_coworking_operation_repository,
    get_coworking_service,
)


router = APIRouter(prefix="/api/v1/admin/coworking", tags=["admin-coworking"])
LATEST_REOPEN_HOUR = 21


class CoworkingState(BaseModel):
    status: Literal["open", "close", "unknown"]
    responsible_id: int | None = None
    responsible_name: str | None = None
    responsible_username: str | None = None
    changed_at: datetime | None = None
    reopens_at: datetime | None = None
    auto_closes_at: datetime | None = None
    subscriber_count: int = 0
    can_gain_control: bool = False
    replayed: bool = False


class CoworkingStatusChange(BaseModel):
    action: Literal["open", "close", "gain_control"]
    duration_minutes: int | None = Field(default=None, ge=-1, le=1440)
    reopen_time: str | None = Field(default=None, pattern=r"^(?:[01][0-9]|2[0-3]):[0-5][0-9]$")
    confirmed: bool = False

    @model_validator(mode="after")
    def validate_action(self) -> CoworkingStatusChange:
        if self.action == "close":
            if (self.duration_minutes is None) == (self.reopen_time is None):
                raise ValueError("Choose a duration or reopening time")
            if self.duration_minutes == 0:
                raise ValueError("Duration cannot be zero")
        elif self.duration_minutes is not None or self.reopen_time is not None:
            raise ValueError("Reopening settings are only valid for close")
        return self


def require_permission(user: CurrentUser) -> None:
    if not has_permission(
        user,
        "coworking.manage",
        ResourceScope(community_id=1),
    ):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Forbidden")


def _actor(user: CurrentUser) -> TelegramUser:
    return TelegramUser(
        tg_id=user.id,
        first_name=escape(user.first_name),
        last_name=escape(user.last_name) if user.last_name else None,
        username=user.username,
        is_premium=user.is_premium,
        language_code=user.language_code,
        is_admin=True,
    )


def _messages(actor: TelegramUser) -> dict[str, str]:
    mention = get_user_mention(actor)
    opened = f"🟢 Коворкинг ITAM открыт \n\nОтветственный: {mention}"
    closed = f"🔑🔴 Коворкинг ITAM закрыт \n\nОтветственный: {mention}"
    return {
        "opened": opened,
        "closed": closed,
        "autoclose": closed,
        "autoclose_admin": (
            "<b>Коворкинг был автоматически закрыт в 22:00.</b>\n"
            f"Ответственный: {mention}"
        ),
    }


async def _state(
    service: CoworkingService,
    *,
    actor_id: int,
    replayed: bool = False,
) -> CoworkingState:
    current = await service.get_status()
    subscriber_count = await service.get_subscriber_count()
    if current is None:
        return CoworkingState(
            status="unknown",
            subscriber_count=subscriber_count,
            replayed=replayed,
        )
    reopens_at = None
    auto_closes_at = None
    if current.status == CoworkingStatus.CLOSE and current.duration:
        jobs = await service.scheduler.get_jobs("coworking_status")
        reopens_at = jobs.get("coworking_status") or current.time + timedelta(minutes=current.duration)
    if current.status == CoworkingStatus.OPEN:
        jobs = await service.scheduler.get_jobs("coworking_autoclose")
        auto_closes_at = jobs.get("coworking_autoclose")
    normalized_status: Literal["open", "close"] = (
        "open" if current.status == CoworkingStatus.OPEN else "close"
    )
    return CoworkingState(
        status=normalized_status,
        responsible_id=current.responsible_id,
        responsible_name=current.responsible_name or current.responsible_mention,
        responsible_username=current.responsible_username,
        changed_at=current.time,
        reopens_at=reopens_at,
        auto_closes_at=auto_closes_at,
        subscriber_count=subscriber_count,
        can_gain_control=(
            current.status == CoworkingStatus.OPEN
            and current.responsible_id != actor_id
        ),
        replayed=replayed,
    )


@router.get("", response_model=CoworkingState)
async def get_coworking_state(
    user: CurrentUser,
    service: Annotated[CoworkingService, Depends(get_coworking_service)],
) -> CoworkingState:
    require_permission(user)
    return await _state(service, actor_id=user.id)


@router.post("/status", response_model=CoworkingState)
async def change_coworking_status(
    payload: CoworkingStatusChange,
    user: CurrentUser,
    service: Annotated[CoworkingService, Depends(get_coworking_service)],
    operations: Annotated[
        CoworkingOperationRepositoryPostgres,
        Depends(get_coworking_operation_repository),
    ],
    idempotency_key: Annotated[
        str,
        Header(alias="Idempotency-Key", min_length=8, max_length=128),
    ],
) -> CoworkingState:
    require_permission(user)
    if not payload.confirmed:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Explicit confirmation is required",
        )

    fingerprint = hashlib.sha256(
        json.dumps(
            payload.model_dump(exclude={"confirmed"} if payload.reopen_time is not None else {"confirmed", "reopen_time"}),
            sort_keys=True,
            separators=(",", ":"),
        ).encode()
    ).hexdigest()
    reservation = await operations.reserve(
        idempotency_key=idempotency_key,
        actor_id=user.id,
        action=payload.action,
        request_fingerprint=fingerprint,
    )
    if reservation == "completed":
        return await _state(service, actor_id=user.id, replayed=True)
    if reservation == "conflict":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Idempotency key was already used for another operation",
        )
    if reservation in {"pending", "failed"}:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                "Operation result is uncertain; refresh the status before trying again"
            ),
        )

    actor = _actor(user)
    messages = _messages(actor)
    try:
        current = await service.get_status()
        if payload.action == "open":
            if current is not None and current.status == CoworkingStatus.OPEN:
                raise ValueError("Coworking is already open; use gain_control")
            await service.open(
                actor,
                notification_message=messages["opened"],
                autoclose_message=messages["autoclose"],
                autoclose_admin_message=messages["autoclose_admin"],
                permission_prevalidated=True,
            )
        elif payload.action == "gain_control":
            if current is None or current.status != CoworkingStatus.OPEN:
                raise ValueError("Coworking must be open to gain control")
            if current.responsible_id == user.id:
                raise ValueError("You are already responsible for the coworking")
            await service.gain_control(
                actor,
                autoclose_message=messages["autoclose"],
                autoclose_admin_message=messages["autoclose_admin"],
                permission_prevalidated=True,
            )
        else:
            if current is not None and current.status == CoworkingStatus.CLOSE:
                raise ValueError("Coworking is already closed")
            now = datetime.now(service.scheduler.timezone)
            duration = payload.duration_minutes
            reopen_at = None
            notification_message = messages["closed"]
            if payload.reopen_time is not None:
                reopen_at = datetime.combine(now.date(), time.fromisoformat(payload.reopen_time), now.tzinfo)
                if reopen_at <= now:
                    raise InvalidCoworkingDuration("reopen_time_passed")
                if reopen_at.time() > time(LATEST_REOPEN_HOUR):
                    raise InvalidCoworkingDuration("after_21_00")
                duration = ceil((reopen_at - now).total_seconds() / 60)
                close_period = f"до {payload.reopen_time} мск"
            elif duration is None:
                raise ValueError("Close duration is required")
            elif duration > 0:
                service.validate_duration(str(duration), now, latest_hour=LATEST_REOPEN_HOUR)
                close_period = f"на {duration} минут"

            if duration > 0:
                notification_message = (
                    f"🔑🔴 Коворкинг ITAM закрыт {close_period}"
                    f"\n\nОтветственный: {get_user_mention(actor)}"
                )
            await service.close(
                actor,
                duration=duration,
                notification_message=notification_message,
                reopen_message=messages["opened"] if duration > 0 else None,
                reopen_at=reopen_at,
                permission_prevalidated=True,
            )
    except (InvalidCoworkingDuration, ValueError) as error:
        await operations.fail(idempotency_key, str(error))
        detail = {
            "after_21_00": "Укажите время открытия не позже 21:00 мск",
            "reopen_time_passed": "Укажите время открытия позже текущего времени по Москве",
            "not_a_positive_integer": "Duration must be a positive number",
        }.get(str(error), str(error))
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=detail) from error
    except Exception as error:
        await operations.fail(idempotency_key, str(error))
        raise

    await operations.complete(idempotency_key)
    return await _state(service, actor_id=user.id)
