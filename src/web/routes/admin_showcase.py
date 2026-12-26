from __future__ import annotations

import base64
import csv
import logging
import secrets
import json
from datetime import date, datetime
from io import StringIO
from typing import Annotated, Any
from urllib.parse import urlsplit, urlunsplit

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from fastapi.responses import Response
from redis.exceptions import RedisError

from bot.settings import Settings
from community.analyst import AnalystCounts, MentorCount, MentorshipCount
from community.access import ResourceScope, has_permission
from community.showcase import (
    AdminMentorshipRequest,
    AdminMentor,
    AdminMentorSummary,
    MentorCreate,
    MentorUpdate,
    MentorshipProgramSettings,
    MentorshipProgramSettingsUpdate,
    MentorshipRequestUpdate,
    ShowcaseService,
)
from community.attendance import UserLookup
from repositories.community.analyst import AnalystReadRepository
from web.analyst import analyst_projection, get_analyst_reads
from web.dependencies import CurrentUser, get_settings, get_showcase_service

from web.mentorship_exports import (
    EXPORT_TTL_SECONDS, MentorshipExportRequest, PreparedMentorshipExport,
    build_mentorship_export, export_key, require_export_access,
)


router = APIRouter(prefix="/api/v1/admin", tags=["admin-showcase"])
log = logging.getLogger("uvicorn.error")


def _export_redis(request: Request) -> Any:
    return getattr(request.app.state, "export_redis", None) or request.app.state.redis


def mentorship_csv(rows: list[dict[str, object]], *, columns: list[str], filename: str) -> Response:
    output = StringIO(newline="")
    writer = csv.writer(output)
    headers = list(rows[0]) if rows else columns
    writer.writerow(headers)
    for row in rows:
        cells: list[object] = []
        for header in headers:
            value = row.get(header)
            if value is None:
                value = ""
            elif isinstance(value, (dict, list)):
                value = json.dumps(value, ensure_ascii=False)
            elif isinstance(value, (date, datetime)):
                value = value.isoformat()
            elif isinstance(value, bool):
                value = str(value).lower()
            if isinstance(value, str) and value.lstrip().startswith(("=", "+", "-", "@")):
                value = "'" + value
            cells.append(value)
        writer.writerow(cells)
    return Response(
        content="\ufeff" + output.getvalue(),
        media_type="text/csv; charset=utf-8",
        headers={
            "Content-Disposition": f"attachment; filename={filename}",
            "Cache-Control": "private, no-store",
            "X-Content-Type-Options": "nosniff",
        },
    )


def require_mentorship(user: CurrentUser, community_id: int = 1) -> None:
    if not has_permission(
        user,
        "mentorship.manage",
        ResourceScope(community_id=community_id),
    ):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Forbidden")


def require_mentor_profiles(user: CurrentUser, community_id: int = 1) -> None:
    """Allow mentorship managers to own mentor profiles without all CMS content."""
    scope = ResourceScope(community_id=community_id)
    if not (
        has_permission(user, "mentorship.manage", scope)
        or has_permission(user, "content.write", scope)
    ):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Forbidden")


@router.get("/mentors", response_model=list[AdminMentorSummary] | AnalystCounts[MentorCount])
async def list_mentors(
    user: CurrentUser,
    service: Annotated[ShowcaseService, Depends(get_showcase_service)],
    reads: AnalystReadRepository = Depends(get_analyst_reads),
) -> list[AdminMentorSummary] | AnalystCounts[MentorCount]:
    if analyst_projection(user, ResourceScope(community_id=1), "mentorship.manage", "content.write"):
        return await reads.mentors(1)
    return await service.repository.list_admin_mentors(community_id=1)


@router.get("/mentors.csv", response_class=Response)
async def export_mentors(
    user: CurrentUser,
    service: Annotated[ShowcaseService, Depends(get_showcase_service)],
) -> Response:
    require_mentor_profiles(user)
    return mentorship_csv(
        await service.repository.export_mentors(community_id=1),
        columns=[
            "id", "community_id", "slug", "display_name", "headline", "bio",
            "work_experience", "help_topics", "audiences", "specialties",
            "formats", "links", "availability_status", "status", "photo_url",
            "source_url", "sort_order", "created_by", "updated_by",
            "published_at", "created_at", "updated_at", "telegram_user_id",
            "card_position", "telegram_username", "telegram_user_name",
        ],
        filename="itam-mentors.csv",
    )


@router.get("/mentors/users", response_model=list[UserLookup])
async def search_mentor_users(
    user: CurrentUser,
    service: Annotated[ShowcaseService, Depends(get_showcase_service)],
    query: str = Query(default="", max_length=128),
) -> list[UserLookup]:
    require_mentor_profiles(user)
    return await service.repository.search_users(query, limit=20)


@router.get("/mentors/export.csv", response_class=Response)
async def export_mentors_detailed(
    user: CurrentUser,
    service: Annotated[ShowcaseService, Depends(get_showcase_service)],
) -> Response:
    require_mentor_profiles(user)
    return await build_mentorship_export("mentors", service.repository)


@router.get("/mentors/{mentor_id}", response_model=AdminMentor)
async def get_mentor(
    mentor_id: int,
    user: CurrentUser,
    service: Annotated[ShowcaseService, Depends(get_showcase_service)],
) -> AdminMentor:
    require_mentor_profiles(user)
    mentor = await service.repository.get_admin_mentor(mentor_id=mentor_id)
    if mentor is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Mentor not found")
    return mentor


@router.post("/mentors", response_model=AdminMentor, status_code=status.HTTP_201_CREATED)
async def create_mentor(
    payload: MentorCreate,
    user: CurrentUser,
    service: Annotated[ShowcaseService, Depends(get_showcase_service)],
) -> AdminMentor:
    require_mentor_profiles(user, payload.community_id)
    try:
        return await service.create_mentor(payload, actor_id=user.id)
    except ValueError as error:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(error)) from error


@router.patch("/mentors/{mentor_id}", response_model=AdminMentor)
async def update_mentor(
    mentor_id: int,
    payload: MentorUpdate,
    user: CurrentUser,
    service: Annotated[ShowcaseService, Depends(get_showcase_service)],
) -> AdminMentor:
    require_mentor_profiles(user)
    try:
        mentor = await service.update_mentor(mentor_id, payload, actor_id=user.id)
    except ValueError as error:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(error)) from error
    if mentor is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Mentor not found")
    return mentor


@router.get("/mentorship/requests", response_model=list[AdminMentorshipRequest] | AnalystCounts[MentorshipCount])
async def list_requests(
    user: CurrentUser,
    service: Annotated[ShowcaseService, Depends(get_showcase_service)],
    request_status: Annotated[str | None, Query(alias="status", max_length=32)] = None,
    reads: AnalystReadRepository = Depends(get_analyst_reads),
) -> list[AdminMentorshipRequest] | AnalystCounts[MentorshipCount]:
    if analyst_projection(user, ResourceScope(community_id=1), "mentorship.manage"):
        return await reads.mentorship(1, request_status)
    return await service.repository.list_requests(status=request_status)


@router.get("/mentorship/requests.csv", response_class=Response)
async def export_requests(
    user: CurrentUser,
    service: Annotated[ShowcaseService, Depends(get_showcase_service)],
) -> Response:
    require_mentorship(user)
    return mentorship_csv(
        await service.repository.export_requests(),
        columns=[
            "id", "mentor_id", "user_id", "goal", "context",
            "preferred_format", "status", "admin_note", "handled_by",
            "created_at", "updated_at", "mentor_slug", "mentor_name",
            "user_username", "user_name", "current_stage_entered_at",
            "return_count", "stage_history",
        ],
        filename="itam-mentorship-requests.csv",
    )


@router.get("/mentorship/events.csv", response_class=Response)
async def export_mentorship_events(
    user: CurrentUser,
    service: Annotated[ShowcaseService, Depends(get_showcase_service)],
) -> Response:
    require_mentorship(user)
    return mentorship_csv(
        await service.repository.export_mentorship_events(),
        columns=[
            "event_id", "user_id", "occurred_at", "event_name", "mentor_id",
            "mentor_slug", "card_position", "matching", "form_element",
            "visit_id", "request_id", "user_username", "user_name",
            "properties_json",
        ],
        filename="itam-mentorship-events.csv",
    )


@router.get("/mentorship/requests/export.csv", response_class=Response)
async def export_requests_detailed(
    user: CurrentUser,
    service: Annotated[ShowcaseService, Depends(get_showcase_service)],
) -> Response:
    require_mentorship(user)
    return await build_mentorship_export("requests", service.repository)


@router.post("/mentorship/exports", response_model=PreparedMentorshipExport)
async def prepare_mentorship_export(
    payload: MentorshipExportRequest,
    request: Request,
    response: Response,
    user: CurrentUser,
    service: Annotated[ShowcaseService, Depends(get_showcase_service)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> PreparedMentorshipExport:
    require_export_access(user, payload.kind)
    document = await build_mentorship_export(payload.kind, service.repository)
    token = secrets.token_urlsafe(32)
    try:
        await _export_redis(request).set(export_key(token), json.dumps({
            "user_id": user.id, "kind": payload.kind,
            "content": base64.b64encode(document.body).decode("ascii"),
            "headers": dict(document.headers),
        }), ex=EXPORT_TTL_SECONDS)
    except (RedisError, TimeoutError) as error:
        log.warning(
            "admin_showcase_export_storage outcome=error stage=write error_type=%s",
            type(error).__name__,
        )
        raise HTTPException(
            status_code=503,
            detail="Временное хранилище выгрузок недоступно. Повторите попытку позже.",
        ) from error
    # Telegram's native downloader cannot attach the admin's session header.
    public = urlsplit(settings.mini_app_url)
    base_path = public.path.rstrip("/").rsplit("/", 1)[0]
    url = urlunsplit((public.scheme, public.netloc,
        f"{base_path}/api/v1/public/mentorship-exports/{token}", "", ""))
    response.headers["Cache-Control"] = "no-store"
    filename = "itam-mentors.csv" if payload.kind == "mentors" else "itam-mentorship-requests.csv"
    return PreparedMentorshipExport(url=url, filename=filename)


@router.patch(
    "/mentorship/requests/{request_id}", response_model=AdminMentorshipRequest
)
async def update_request(
    request_id: int,
    payload: MentorshipRequestUpdate,
    user: CurrentUser,
    service: Annotated[ShowcaseService, Depends(get_showcase_service)],
) -> AdminMentorshipRequest:
    require_mentorship(user)
    try:
        request = await service.update_request(request_id, payload, actor_id=user.id)
    except ValueError as error:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(error)) from error
    if request is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Request not found")
    return request


@router.get("/mentorship/settings", response_model=MentorshipProgramSettings)
async def get_mentorship_settings(
    user: CurrentUser,
    service: Annotated[ShowcaseService, Depends(get_showcase_service)],
) -> MentorshipProgramSettings:
    require_mentorship(user)
    return await service.repository.get_program_settings(community_id=1)


@router.put("/mentorship/settings", response_model=MentorshipProgramSettings)
async def update_mentorship_settings(
    payload: MentorshipProgramSettingsUpdate,
    user: CurrentUser,
    service: Annotated[ShowcaseService, Depends(get_showcase_service)],
) -> MentorshipProgramSettings:
    require_mentorship(user)
    settings = await service.repository.update_program_settings(
        payload,
        community_id=1,
        actor_id=user.id,
    )
    await service.audit.record(
        actor_id=user.id,
        action="mentorship.settings_updated",
        entity_type="community",
        entity_id="1",
        details={
            "notification_chat_id": payload.notification_chat_id,
            "notification_thread_id": payload.notification_thread_id,
        },
    )
    return settings
