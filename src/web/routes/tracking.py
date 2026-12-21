from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Response, status

from bot.settings import Settings
from community.tracking import AnalyticsEventCreate, SERVER_OUTCOME_EVENTS, UnknownAnalyticsEventError
from repositories.community import PostgresTrackingRepository
from web.dependencies import CurrentUser, get_settings, get_tracking_repository


router = APIRouter(prefix="/api/v1/analytics", tags=["analytics"])


@router.post(
    "/events",
    status_code=status.HTTP_204_NO_CONTENT,
    response_class=Response,
    response_model=None,
)
async def record_event(
    payload: AnalyticsEventCreate,
    user: CurrentUser,
    repository: Annotated[PostgresTrackingRepository, Depends(get_tracking_repository)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> None:
    if not settings.feature_analytics_enabled:
        return
    # These outcomes are recorded by their authoritative server paths. Ignore
    # client copies rather than double-counting or accepting a forged success.
    if payload.event_name == "mentorship_requested" or payload.event_name in SERVER_OUTCOME_EVENTS:
        return
    try:
        await repository.record(user_id=user.id, event=payload)
    except UnknownAnalyticsEventError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error
