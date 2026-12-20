from __future__ import annotations

import asyncio
import logging
from time import monotonic
from typing import Annotated, Awaitable, Literal, TypeVar

from fastapi import APIRouter, Depends, HTTPException, Response, status
from pydantic import BaseModel, Field

from community.auth import TelegramInitDataError, WebAuthService
from community.events import EventService, EventSummary
from community.models import AuthenticatedUser, WebSession
from community.participation import Application, ParticipationService
from repositories.community import PostgresPersonalDataConsentRepository
from web.dependencies import (
    CurrentToken,
    CurrentUser,
    get_auth_service,
    get_event_service,
    get_participation_service,
    get_personal_data_consent_repository,
)
from web.observability import current_request_id


router = APIRouter(prefix="/api/v1/auth", tags=["auth"])
log = logging.getLogger(__name__)
T = TypeVar("T")


async def _timed_bootstrap_part(
    stage: str,
    operation: Awaitable[T],
) -> T:
    started_at = monotonic()
    try:
        result = await operation
    except Exception as error:
        log.warning(
            "auth_bootstrap_part request_id=%s stage=%s outcome=error "
            "duration_ms=%s error_type=%s",
            current_request_id(),
            stage,
            round((monotonic() - started_at) * 1000, 1),
            type(error).__name__,
        )
        raise
    log.info(
        "auth_bootstrap_part request_id=%s stage=%s outcome=ok duration_ms=%s",
        current_request_id(),
        stage,
        round((monotonic() - started_at) * 1000, 1),
    )
    return result


class TelegramAuthRequest(BaseModel):
    init_data: str = Field(min_length=1, max_length=16_384)
    personal_data_consent: Literal[True] | None = None


class TelegramBootstrapSession(WebSession):
    events: list[EventSummary] = Field(default_factory=list)
    applications: list[Application] = Field(default_factory=list)
    bootstrap_errors: list[str] = Field(default_factory=list)


@router.post("/telegram", response_model=TelegramBootstrapSession)
async def telegram_auth(
    payload: TelegramAuthRequest,
    auth_service: Annotated[WebAuthService, Depends(get_auth_service)],
    event_service: Annotated[EventService, Depends(get_event_service)],
    participation: Annotated[ParticipationService, Depends(get_participation_service)],
    consent_repository: Annotated[
        PostgresPersonalDataConsentRepository,
        Depends(get_personal_data_consent_repository),
    ],
) -> TelegramBootstrapSession:
    auth_started_at = monotonic()
    try:
        session = await auth_service.authenticate(payload.init_data)
    except TelegramInitDataError as error:
        log.warning(
            "auth_attempt request_id=%s outcome=rejected reason=%s duration_ms=%s",
            current_request_id(),
            error.code,
            round((monotonic() - auth_started_at) * 1000, 1),
        )
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=str(error),
        ) from error
    except Exception as error:
        log.warning(
            "auth_attempt request_id=%s outcome=error duration_ms=%s error_type=%s",
            current_request_id(),
            round((monotonic() - auth_started_at) * 1000, 1),
            type(error).__name__,
        )
        raise
    log.info(
        "auth_attempt request_id=%s outcome=ok duration_ms=%s",
        current_request_id(),
        round((monotonic() - auth_started_at) * 1000, 1),
    )

    if (
        not session.user.personal_data_consent.accepted
        and payload.personal_data_consent is True
    ):
        session.user.personal_data_consent = await _timed_bootstrap_part(
            "personal_data_consent",
            consent_repository.accept(
                user_id=session.user.id,
                source="mini_app_onboarding",
            ),
        )

    if not session.user.personal_data_consent.accepted:
        return TelegramBootstrapSession(
            **session.model_dump(),
            events=[],
            applications=[],
            bootstrap_errors=[],
        )

    event_result, application_result = await asyncio.gather(
        _timed_bootstrap_part(
            "events",
            event_service.list_events(user_id=session.user.id),
        ),
        _timed_bootstrap_part(
            "applications",
            participation.repository.list_user_applications(user_id=session.user.id),
        ),
        return_exceptions=True,
    )
    errors: list[str] = []
    if isinstance(event_result, BaseException):
        events: list[EventSummary] = []
        errors.append("events")
    else:
        events = event_result
    if isinstance(application_result, BaseException):
        applications: list[Application] = []
        errors.append("applications")
    else:
        applications = application_result

    return TelegramBootstrapSession(
        **session.model_dump(),
        events=events,
        applications=applications,
        bootstrap_errors=errors,
    )


@router.get("/me", response_model=AuthenticatedUser)
async def me(user: CurrentUser) -> AuthenticatedUser:
    return user


@router.delete(
    "/session",
    status_code=status.HTTP_204_NO_CONTENT,
    response_class=Response,
    response_model=None,
)
async def logout(
    token: CurrentToken,
    auth_service: Annotated[WebAuthService, Depends(get_auth_service)],
) -> None:
    await auth_service.revoke(token)
