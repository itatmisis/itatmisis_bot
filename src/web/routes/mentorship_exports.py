from __future__ import annotations

import base64
import hashlib
import json
import re
import secrets
from typing import Annotated, Literal
from urllib.parse import urlsplit, urlunsplit

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel

from bot.settings import Settings
from community.auth import WebAuthService
from community.showcase import ShowcaseService
from web.dependencies import CurrentUser, get_auth_service, get_settings, get_showcase_service
from web.routes.admin_showcase import (
    export_mentors,
    export_mentorship_events,
    export_requests,
    require_mentor_profiles,
    require_mentorship,
)


router = APIRouter(prefix="/api/v1", tags=["mentorship-exports"])
EXPORT_TTL_SECONDS = 300
ExportKind = Literal["requests", "mentors", "events"]


class MentorshipExportRequest(BaseModel):
    kind: ExportKind


class PreparedMentorshipExport(BaseModel):
    url: str
    filename: str
    expires_in: int = EXPORT_TTL_SECONDS


def export_key(token: str) -> str:
    return "mentorship-export:" + hashlib.sha256(token.encode()).hexdigest()


def require_export_access(kind: ExportKind, user: CurrentUser) -> None:
    if kind == "mentors":
        require_mentor_profiles(user)
    else:
        require_mentorship(user)


@router.post("/admin/mentorship-exports", response_model=PreparedMentorshipExport)
async def prepare_mentorship_export(
    payload: MentorshipExportRequest,
    request: Request,
    response: Response,
    user: CurrentUser,
    service: Annotated[ShowcaseService, Depends(get_showcase_service)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> PreparedMentorshipExport:
    require_export_access(payload.kind, user)
    document = await {
        "requests": export_requests,
        "mentors": export_mentors,
        "events": export_mentorship_events,
    }[payload.kind](user, service)
    filename = {
        "requests": "itam-mentorship-requests.csv",
        "mentors": "itam-mentors.csv",
        "events": "itam-mentorship-events.csv",
    }[payload.kind]
    token = secrets.token_urlsafe(32)
    await request.app.state.redis.set(export_key(token), json.dumps({
        "user_id": user.id,
        "kind": payload.kind,
        "content": base64.b64encode(document.body).decode("ascii"),
        "headers": dict(document.headers),
    }), ex=EXPORT_TTL_SECONDS)
    public = urlsplit(settings.mini_app_url)
    base_path = public.path.rstrip("/").rsplit("/", 1)[0]
    url = urlunsplit((public.scheme, public.netloc, f"{base_path}/api/v1/public/mentorship-exports/{token}", "", ""))
    response.headers["Cache-Control"] = "no-store"
    return PreparedMentorshipExport(url=url, filename=filename)


@router.get("/public/mentorship-exports/{token}", response_class=Response)
@router.head("/public/mentorship-exports/{token}", response_class=Response, include_in_schema=False)
async def download_mentorship_export(
    token: str,
    request: Request,
    auth_service: Annotated[WebAuthService, Depends(get_auth_service)],
) -> Response:
    if not re.fullmatch(r"[A-Za-z0-9_-]{43}", token):
        raise HTTPException(status_code=404, detail="Файл не найден")
    cached = await request.app.state.redis.get(export_key(token))
    if cached is None:
        raise HTTPException(status_code=410, detail="Срок ссылки истёк. Создайте выгрузку ещё раз.")
    document = json.loads(cached)
    user = await auth_service.resolve_user(document["user_id"])
    if user is None or not user.personal_data_consent.accepted:
        raise HTTPException(status_code=403, detail="Нет доступа к файлу")
    require_export_access(document["kind"], user)
    # Keep the token for native downloaders that issue HEAD or retry GET.
    return Response(content=base64.b64decode(document["content"]), headers={
        **document["headers"],
        "Cache-Control": "private, no-store",
        "Access-Control-Allow-Origin": "https://web.telegram.org",
    })
