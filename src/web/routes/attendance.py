from __future__ import annotations

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from community.attendance import (
    AttendanceError,
    AttendanceConflict,
    AttendanceNotFound,
    AttendanceResult,
    AttendanceService,
    AttendanceDisplaySnapshot,
    GroupLeaderboardEntry,
    LeaderboardEntry,
    PointsAccount,
)
from community.tracking_outcomes import checkin_succeeded
from bot.settings import Settings
from web.dependencies import CurrentUser, TrackOutcome, get_attendance_service, get_settings


router = APIRouter(prefix="/api/v1", tags=["attendance"])


class SelfCheckInRequest(BaseModel):
    token: str = Field(min_length=20, max_length=1024)


@router.get(
    "/public/attendance-displays/{token}",
    response_model=AttendanceDisplaySnapshot,
)
async def attendance_display(
    token: str,
    service: Annotated[AttendanceService, Depends(get_attendance_service)],
) -> AttendanceDisplaySnapshot:
    try:
        return await service.display_snapshot(token)
    except AttendanceNotFound as error:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail=str(error)
        ) from error
    except AttendanceError as error:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail=str(error)
        ) from error


class DisplayStateRequest(BaseModel):
    control: str = Field(min_length=43, max_length=43, pattern=r"^[A-Za-z0-9_-]{43}$")
    opened: bool
    version: int = Field(ge=1, le=2_147_483_647)


@router.put("/public/attendance-displays/schedule-{key}/state", status_code=204)
async def change_display_state(
    key: UUID, payload: DisplayStateRequest,
    service: Annotated[AttendanceService, Depends(get_attendance_service)],
) -> Response:
    try:
        await service.change_display_state(key, payload.control, opened=payload.opened, version=payload.version)
    except AttendanceNotFound as error:
        raise HTTPException(404, str(error)) from error
    except AttendanceConflict as error:
        raise HTTPException(409, str(error)) from error
    return Response(status_code=204)


@router.post("/attendance/check-in", response_model=AttendanceResult)
async def self_check_in(
    payload: SelfCheckInRequest,
    user: CurrentUser,
    track_outcome: TrackOutcome,
    service: Annotated[AttendanceService, Depends(get_attendance_service)],
) -> AttendanceResult | JSONResponse:
    try:
        result = await service.self_check_in(payload.token, user_id=user.id)
        checkin_succeeded(track_outcome, result, "mini_app_qr")
        return result
    except AttendanceError as error:
        return JSONResponse(
            status_code=404 if isinstance(error, AttendanceNotFound) else 409,
            content={"detail": str(error), "code": error.code,
                     "occurrence_id": error.occurrence_id},
        )


@router.get("/me/points", response_model=PointsAccount)
async def my_points(
    user: CurrentUser,
    service: Annotated[AttendanceService, Depends(get_attendance_service)],
    campaign_id: int | None = Query(default=None, gt=0),
) -> PointsAccount:
    return await service.repository.get_points(user_id=user.id, campaign_id=campaign_id)


@router.get("/leaderboards/{campaign_id}", response_model=list[LeaderboardEntry])
async def leaderboard(
    campaign_id: int,
    user: CurrentUser,
    service: Annotated[AttendanceService, Depends(get_attendance_service)],
    settings: Annotated[Settings, Depends(get_settings)],
    limit: int = Query(default=100, ge=1, le=500),
) -> list[LeaderboardEntry]:
    if not settings.feature_leaderboard_enabled:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Disabled")
    return await service.repository.get_leaderboard(
        campaign_id=campaign_id, limit=limit
    )


@router.get(
    "/leaderboards/{campaign_id}/groups",
    response_model=list[GroupLeaderboardEntry],
)
async def group_leaderboard(
    campaign_id: int,
    user: CurrentUser,
    service: Annotated[AttendanceService, Depends(get_attendance_service)],
    settings: Annotated[Settings, Depends(get_settings)],
    limit: int = Query(default=100, ge=1, le=500),
) -> list[GroupLeaderboardEntry]:
    if not settings.feature_leaderboard_enabled:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Disabled")
    return await service.repository.get_group_leaderboard(
        campaign_id=campaign_id,
        limit=limit,
    )
