from __future__ import annotations

import base64
import hashlib
import json
import logging
import re
import secrets
from typing import Annotated, Any, Literal, Self
from urllib.parse import urlsplit, urlunsplit

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field, model_validator
from redis.exceptions import RedisError
from starlette.concurrency import run_in_threadpool

from bot.settings import Settings
from community.access import ResourceScope, has_permission
from community.attendance import AttendanceExportScope, AttendanceService
from community.auth import WebAuthService
from community.events import EventService
from community.models import AuthenticatedUser
from community.series import SeriesService
from web.attendance_exports import ExportFormat, attendance_export, course_attendance_matrix_export
from web.dependencies import (
    CurrentUser, get_attendance_service, get_auth_service, get_event_service,
    get_series_service, get_settings,
)
from web.routes.admin_attendance import require_occurrence_permission
from web.routes.admin_events import load_admin_event


router = APIRouter(prefix="/api/v1", tags=["attendance-exports"])
EXPORT_TTL_SECONDS = 300
log = logging.getLogger("uvicorn.error")


def _export_redis(request: Request) -> Any:
    return getattr(request.app.state, "export_redis", None) or request.app.state.redis


class AttendanceExportRequest(BaseModel):
    scope: AttendanceExportScope
    resource_id: int = Field(gt=0)
    file_format: ExportFormat = "xlsx"
    layout: Literal["records", "matrix"] = "records"

    @model_validator(mode="after")
    def matrix_requires_course_excel(self) -> Self:
        if self.layout == "matrix" and (self.scope != "series" or self.file_format != "xlsx"):
            raise ValueError("Таблица по занятиям доступна для курса в формате Excel")
        return self


class PreparedAttendanceExport(BaseModel):
    url: str
    filename: str
    expires_in: int = EXPORT_TTL_SECONDS


async def require_export_access(
    payload: AttendanceExportRequest,
    user: AuthenticatedUser,
    attendance_service: AttendanceService,
    event_service: EventService,
    series_service: SeriesService,
) -> None:
    if payload.scope == "occurrence":
        await require_occurrence_permission(payload.resource_id, user, attendance_service)
        return
    if payload.scope == "event":
        await load_admin_event(payload.resource_id, user, event_service, permission="attendance.manage")
        return
    course = await series_service.repository.get_series(
        series_id=payload.resource_id, user_id=user.id, include_unpublished=True,
    )
    if course is None or course.series_type != "course":
        raise HTTPException(status_code=404, detail="Курс не найден")
    if not has_permission(user, "attendance.manage", ResourceScope(
        community_id=course.community_id, series_id=course.id,
        club_id=course.attribution.lead_club_id,
    )):
        raise HTTPException(status_code=403, detail="Нет доступа к посещаемости курса")


def export_key(token: str) -> str:
    return "attendance-export:" + hashlib.sha256(token.encode()).hexdigest()


@router.post("/admin/attendance-exports", response_model=PreparedAttendanceExport)
async def prepare_attendance_export(
    payload: AttendanceExportRequest,
    request: Request,
    response: Response,
    user: CurrentUser,
    attendance_service: Annotated[AttendanceService, Depends(get_attendance_service)],
    event_service: Annotated[EventService, Depends(get_event_service)],
    series_service: Annotated[SeriesService, Depends(get_series_service)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> PreparedAttendanceExport:
    await require_export_access(payload, user, attendance_service, event_service, series_service)
    records = await attendance_service.repository.list_attendance_for_export(
        scope=payload.scope, resource_id=payload.resource_id,
    )
    suffix = "-by-lesson" if payload.layout == "matrix" else ""
    filename = f"itam-{payload.scope}-{payload.resource_id}-attendance{suffix}.{payload.file_format}"
    # Workbook generation must not block check-ins and other API requests.
    if payload.layout == "matrix":
        document = await run_in_threadpool(course_attendance_matrix_export, records, filename=filename)
    else:
        document = await run_in_threadpool(
            attendance_export, records, file_format=payload.file_format, filename=filename,
        )
    token = secrets.token_urlsafe(32)
    try:
        await _export_redis(request).set(export_key(token), json.dumps({
            "user_id": user.id, "selection": payload.model_dump(),
            "content": base64.b64encode(document.body).decode("ascii"),
            "headers": dict(document.headers),
        }), ex=EXPORT_TTL_SECONDS)
    except (RedisError, TimeoutError) as error:
        log.warning(
            "attendance_export_storage outcome=error stage=write error_type=%s",
            type(error).__name__,
        )
        raise HTTPException(
            status_code=503,
            detail="Временное хранилище выгрузок недоступно. Повторите попытку позже.",
        ) from error
    # Use the configured public Mini App origin, never the incoming Host header
    # or the session bearer token. Telegram's downloader does not send auth headers.
    public = urlsplit(settings.mini_app_url)
    base_path = public.path.rstrip("/").rsplit("/", 1)[0]
    url = urlunsplit((public.scheme, public.netloc, f"{base_path}/api/v1/public/attendance-exports/{token}", "", ""))
    response.headers["Cache-Control"] = "no-store"
    return PreparedAttendanceExport(url=url, filename=filename)


@router.get("/public/attendance-exports/{token}", response_class=Response)
@router.head("/public/attendance-exports/{token}", response_class=Response, include_in_schema=False)
async def download_attendance_export(
    token: str,
    request: Request,
    auth_service: Annotated[WebAuthService, Depends(get_auth_service)],
    attendance_service: Annotated[AttendanceService, Depends(get_attendance_service)],
    event_service: Annotated[EventService, Depends(get_event_service)],
    series_service: Annotated[SeriesService, Depends(get_series_service)],
) -> Response:
    if not re.fullmatch(r"[A-Za-z0-9_-]{43}", token):
        raise HTTPException(status_code=404, detail="Файл не найден")
    try:
        cached = await _export_redis(request).get(export_key(token))
    except (RedisError, TimeoutError) as error:
        log.warning(
            "attendance_export_storage outcome=error stage=read error_type=%s",
            type(error).__name__,
        )
        raise HTTPException(
            status_code=503,
            detail="Временное хранилище выгрузок недоступно. Повторите попытку позже.",
        ) from error
    if cached is None:
        raise HTTPException(status_code=410, detail="Срок ссылки истёк. Скачайте посещаемость ещё раз.")
    document = json.loads(cached)
    user = await auth_service.resolve_user(document["user_id"])
    if user is None or not user.personal_data_consent.accepted:
        raise HTTPException(status_code=403, detail="Нет доступа к файлу")
    # Recheck current permissions even though the file has already been prepared.
    await require_export_access(
        AttendanceExportRequest.model_validate(document["selection"]), user,
        attendance_service, event_service, series_service,
    )
    # Keep the token until TTL expiry: native downloaders may issue HEAD or retry GET.
    return Response(content=base64.b64decode(document["content"]), headers=document["headers"])
