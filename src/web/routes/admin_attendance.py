from __future__ import annotations

from datetime import UTC, datetime
import csv
from io import StringIO
from typing import Annotated
from urllib.parse import urlencode
from uuid import UUID

from fastapi import APIRouter, Depends, Header, HTTPException, Response, status
from pydantic import BaseModel, Field

from bot.settings import Settings
from community.access import ResourceScope, has_permission
from community.attendance import (
    CheckinSchedule,
    ScheduledCheckin,
    AttendanceConflict,
    AttendanceError,
    AttendanceNotFound,
    AttendanceResult,
    AttendanceRecordView,
    AttendanceDisplayLink,
    AttendanceService,
    AttendanceSession,
    PointsEntry,
    QrChallenge,
    UserLookup,
)
from community.tracking_outcomes import checkin_succeeded
from web.dependencies import CurrentUser, TrackOutcome, get_attendance_service, get_settings
from web.routes.admin_analytics import csv_cell


router = APIRouter(prefix="/api/v1/admin", tags=["admin-attendance"])


class OpenSessionRequest(BaseModel):
    duration_seconds: int = Field(default=7200, ge=60, le=86_400)


class CreateDisplayLinkRequest(BaseModel):
    expires_at: datetime


class ManualCheckInRequest(BaseModel):
    user_id: int = Field(gt=0)


class BonusRequest(BaseModel):
    user_id: int = Field(gt=0)
    points: int = Field(gt=0, le=1000)
    reason: str = Field(min_length=2, max_length=256)


class RevokeAttendanceRequest(BaseModel):
    reason: str = Field(min_length=2, max_length=500)


def with_display_url(
    link: AttendanceDisplayLink,
    settings: Settings,
) -> AttendanceDisplayLink:
    base_url = settings.mini_app_url.rstrip("/") + "/"
    return link.model_copy(
        update={"url": f"{base_url}?{urlencode({'attendance_display': link.token})}"}
    )


@router.get(
    "/occurrences/{occurrence_id}/attendance-display-link",
    response_model=AttendanceDisplayLink | None,
)
async def get_display_link(
    occurrence_id: int,
    user: CurrentUser,
    service: Annotated[AttendanceService, Depends(get_attendance_service)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> AttendanceDisplayLink | None:
    await require_occurrence_permission(occurrence_id, user, service)
    link = await service.get_display_link(occurrence_id)
    return with_display_url(link, settings) if link else None


@router.post(
    "/occurrences/{occurrence_id}/attendance-display-link",
    response_model=AttendanceDisplayLink,
    status_code=status.HTTP_201_CREATED,
)
async def create_display_link(
    occurrence_id: int,
    payload: CreateDisplayLinkRequest,
    user: CurrentUser,
    service: Annotated[AttendanceService, Depends(get_attendance_service)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> AttendanceDisplayLink:
    await require_occurrence_permission(occurrence_id, user, service)
    try:
        link = await service.create_display_link(
            occurrence_id,
            actor_id=user.id,
            expires_at=payload.expires_at,
        )
        return with_display_url(link, settings)
    except AttendanceNotFound as error:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail=str(error)
        ) from error
    except AttendanceError as error:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(error)
        ) from error


@router.delete(
    "/occurrences/{occurrence_id}/attendance-display-link",
    status_code=status.HTTP_204_NO_CONTENT,
    response_class=Response,
    response_model=None,
)
async def revoke_display_link(
    occurrence_id: int,
    user: CurrentUser,
    service: Annotated[AttendanceService, Depends(get_attendance_service)],
) -> None:
    await require_occurrence_permission(occurrence_id, user, service)
    if not await service.revoke_display_link(occurrence_id, actor_id=user.id):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Display link not found"
        )



@router.get("/occurrences/{occurrence_id}/scheduled-checkins")
async def scheduled_checkins(
    occurrence_id: int, user: CurrentUser,
    service: Annotated[AttendanceService, Depends(get_attendance_service)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> list[ScheduledCheckin]:
    await require_occurrence_permission(occurrence_id, user, service)
    base = settings.mini_app_url.rstrip("/") + "/"
    return [item.model_copy(update={"url": f"{base}?attendance_display=schedule-{item.key}#control={service.display_signer.control_token(item.key)}"})
            for item in await service.repository.list_scheduled_checkins(occurrence_id)]


@router.put("/occurrences/{occurrence_id}/scheduled-checkins/{key}", status_code=204, response_class=Response)
async def save_scheduled_checkin(
    occurrence_id: int, key: UUID, payload: CheckinSchedule, user: CurrentUser,
    service: Annotated[AttendanceService, Depends(get_attendance_service)],
) -> Response:
    await require_occurrence_permission(occurrence_id, user, service)
    try:
        await service.repository.save_scheduled_checkin(occurrence_id, key, payload, user.id)
    except AttendanceNotFound as error:
        raise HTTPException(404, str(error)) from error
    except AttendanceConflict as error:
        raise HTTPException(409, str(error)) from error
    await service.audit.record(actor_id=user.id, action="attendance_schedule.saved",
                               entity_type="event_occurrence", entity_id=str(occurrence_id))
    return Response(status_code=204)


@router.delete("/occurrences/{occurrence_id}/scheduled-checkins/{key}", status_code=204, response_class=Response)
async def remove_scheduled_checkin(
    occurrence_id: int, key: UUID, user: CurrentUser,
    service: Annotated[AttendanceService, Depends(get_attendance_service)],
) -> Response:
    await require_occurrence_permission(occurrence_id, user, service)
    if await service.repository.remove_scheduled_checkin(occurrence_id, key):
        await service.audit.record(actor_id=user.id, action="attendance_schedule.removed",
                                   entity_type="event_occurrence", entity_id=str(occurrence_id))
    return Response(status_code=204)


async def require_occurrence_permission(
    occurrence_id: int,
    user: CurrentUser,
    service: Annotated[AttendanceService, Depends(get_attendance_service)],
) -> tuple[AttendanceService, ResourceScope]:
    values = await service.repository.get_occurrence_scope(occurrence_id)
    if values is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Occurrence not found"
        )
    community_id, event_id, campaign_id, series_id, lead_club_id = values
    scope = ResourceScope(
        community_id=community_id,
        event_id=event_id,
        campaign_id=campaign_id,
        series_id=series_id,
        club_id=lead_club_id,
    )
    if not has_permission(user, "attendance.manage", scope):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Forbidden")
    return service, scope


@router.post(
    "/occurrences/{occurrence_id}/attendance-sessions",
    response_model=AttendanceSession,
    status_code=status.HTTP_201_CREATED,
)
async def open_session(
    occurrence_id: int,
    payload: OpenSessionRequest,
    user: CurrentUser,
    service: Annotated[AttendanceService, Depends(get_attendance_service)],
) -> AttendanceSession:
    await require_occurrence_permission(occurrence_id, user, service)
    try:
        return await service.open_session(
            occurrence_id,
            actor_id=user.id,
            duration_seconds=payload.duration_seconds,
        )
    except AttendanceNotFound as error:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail=str(error)
        ) from error
    except AttendanceConflict as error:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail=str(error)
        ) from error
    except AttendanceError as error:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail=str(error)
        ) from error


@router.get(
    "/occurrences/{occurrence_id}/attendance-session",
    response_model=AttendanceSession | None,
)
async def get_open_session(
    occurrence_id: int,
    user: CurrentUser,
    service: Annotated[AttendanceService, Depends(get_attendance_service)],
) -> AttendanceSession | None:
    await require_occurrence_permission(occurrence_id, user, service)
    return await service.repository.get_open_session(occurrence_id)


@router.get("/attendance-sessions/{session_id}/challenge", response_model=QrChallenge)
async def challenge(
    session_id: int,
    user: CurrentUser,
    service: Annotated[AttendanceService, Depends(get_attendance_service)],
) -> QrChallenge:
    session = await service.repository.get_session(session_id)
    if session is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Session not found"
        )
    await require_occurrence_permission(session.occurrence_id, user, service)
    try:
        return service.signer.issue(session)
    except AttendanceError as error:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail=str(error)
        ) from error


@router.delete(
    "/attendance-sessions/{session_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    response_class=Response,
    response_model=None,
)
async def close_session(
    session_id: int,
    user: CurrentUser,
    service: Annotated[AttendanceService, Depends(get_attendance_service)],
) -> None:
    session = await service.repository.get_session(session_id)
    if session is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Session not found"
        )
    await require_occurrence_permission(session.occurrence_id, user, service)
    await service.close_session(session_id, actor_id=user.id)


@router.post(
    "/occurrences/{occurrence_id}/manual-check-in",
    response_model=AttendanceResult,
)
async def manual_check_in(
    occurrence_id: int,
    payload: ManualCheckInRequest,
    user: CurrentUser,
    track_outcome: TrackOutcome,
    service: Annotated[AttendanceService, Depends(get_attendance_service)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> AttendanceResult:
    if not settings.feature_manual_checkin_enabled:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Disabled")
    await require_occurrence_permission(occurrence_id, user, service)
    try:
        result = await service.manual_check_in(
            occurrence_id,
            user_id=payload.user_id,
            actor_id=user.id,
        )
        checkin_succeeded(track_outcome, result, "manual")
        return result
    except AttendanceNotFound as error:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail=str(error)
        ) from error
    except AttendanceConflict as error:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail=str(error)
        ) from error


@router.get(
    "/occurrences/{occurrence_id}/attendance",
    response_model=list[AttendanceRecordView],
)
async def list_attendance(
    occurrence_id: int,
    user: CurrentUser,
    service: Annotated[AttendanceService, Depends(get_attendance_service)],
) -> list[AttendanceRecordView]:
    await require_occurrence_permission(occurrence_id, user, service)
    return await service.repository.list_attendance(occurrence_id=occurrence_id)


@router.get(
    "/occurrences/{occurrence_id}/attendance.csv",
    response_class=Response,
)
async def attendance_csv(
    occurrence_id: int,
    user: CurrentUser,
    service: Annotated[AttendanceService, Depends(get_attendance_service)],
) -> Response:
    await require_occurrence_permission(occurrence_id, user, service)
    attendance = await service.repository.list_attendance_for_export(scope="occurrence", resource_id=occurrence_id)
    output = StringIO(newline="")
    writer = csv.writer(output)
    writer.writerow(
        [
            "attendance_id",
            "name",
            "telegram_username",
            "telegram_user_id",
            "educational_group",
            "status",
            "source",
            "checked_in_at",
        ]
    )
    for record in attendance:
        writer.writerow(
            [
                record.id,
                csv_cell(record.display_name),
                csv_cell(f"@{record.username}" if record.username else ""),
                record.user_id,
                csv_cell(record.educational_group or ""),
                record.status,
                record.source,
                record.checked_in_at.isoformat() if record.checked_in_at else "",
            ]
        )
    return Response(
        content="\ufeff" + output.getvalue(),
        media_type="text/csv; charset=utf-8",
        headers={
            "Content-Disposition": (
                f"attachment; filename=itam-occurrence-{occurrence_id}-attendance.csv"
            ),
            "X-Content-Type-Options": "nosniff",
        },
    )


@router.get(
    "/occurrences/{occurrence_id}/users",
    response_model=list[UserLookup],
)
async def search_users(
    occurrence_id: int,
    user: CurrentUser,
    service: Annotated[AttendanceService, Depends(get_attendance_service)],
    query: str = "",
    limit: int = 15,
) -> list[UserLookup]:
    await require_occurrence_permission(occurrence_id, user, service)
    trimmed = query[:100]
    normalized = trimmed.strip().lstrip("@")
    if not normalized or (not normalized.isdigit() and len(normalized) < 3):
        return []
    return await service.repository.search_users(
        query=trimmed,
        limit=max(1, min(limit, 15)),
    )


@router.post(
    "/attendance/{attendance_id}/revoke",
    status_code=status.HTTP_204_NO_CONTENT,
    response_class=Response,
    response_model=None,
)
async def revoke_attendance(
    attendance_id: int,
    payload: RevokeAttendanceRequest,
    user: CurrentUser,
    service: Annotated[AttendanceService, Depends(get_attendance_service)],
) -> None:
    occurrence_id = await service.repository.get_attendance_occurrence_id(attendance_id)
    if occurrence_id is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Attendance not found"
        )
    await require_occurrence_permission(occurrence_id, user, service)
    if not await service.revoke_attendance(
        attendance_id,
        actor_id=user.id,
        reason=payload.reason,
    ):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Attendance not found"
        )


@router.post("/occurrences/{occurrence_id}/bonus", response_model=PointsEntry)
async def grant_bonus(
    occurrence_id: int,
    payload: BonusRequest,
    user: CurrentUser,
    service: Annotated[AttendanceService, Depends(get_attendance_service)],
    settings: Annotated[Settings, Depends(get_settings)],
    idempotency_key: Annotated[
        str,
        Header(alias="Idempotency-Key", min_length=8, max_length=128),
    ],
) -> PointsEntry:
    if not settings.feature_bonus_points_enabled:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Disabled")
    await require_occurrence_permission(occurrence_id, user, service)
    try:
        entry = await service.repository.grant_bonus(
            occurrence_id=occurrence_id,
            user_id=payload.user_id,
            points=payload.points,
            reason=payload.reason,
            idempotency_key=idempotency_key,
            created_by=user.id,
            now=datetime.now(UTC),
        )
    except AttendanceError as error:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail=str(error)
        ) from error
    await service.audit.record(
        actor_id=user.id,
        action="points.bonus_granted",
        entity_type="points_ledger",
        entity_id=str(entry.id),
        details={
            "occurrence_id": occurrence_id,
            "user_id": payload.user_id,
            "points": payload.points,
        },
    )
    return entry
