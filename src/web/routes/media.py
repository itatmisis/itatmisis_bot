from __future__ import annotations

import asyncio
from pathlib import Path
import re
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.responses import FileResponse
from pydantic import BaseModel

from community.access import ResourceScope, has_permission, has_permission_in_any_scope
from community.media import store_image
from services.audit import AdminAuditService
from web.dependencies import CmsMentorActorId, CurrentUser, get_audit_service


router = APIRouter(tags=["media"])
SAFE_IMAGE_NAME = re.compile(r"^[a-f0-9]{64}\.(?:gif|jpg|png|webp)$")
MEDIA_TYPES = {
    "gif": "image/gif",
    "jpg": "image/jpeg",
    "png": "image/png",
    "webp": "image/webp",
}


class ImageUploadView(BaseModel):
    url: str
    content_type: str
    size_bytes: int


async def read_image_body(request: Request, max_bytes: int) -> bytes:
    content_length = request.headers.get("content-length")
    if content_length:
        try:
            if int(content_length) > max_bytes:
                raise HTTPException(
                    status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
                    detail=f"Файл больше {max_bytes // (1024 * 1024)} МБ",
                )
        except ValueError:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Не удалось определить размер файла",
            ) from None

    body = bytearray()
    async for chunk in request.stream():
        body.extend(chunk)
        if len(body) > max_bytes:
            raise HTTPException(
                status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
                detail=f"Файл больше {max_bytes // (1024 * 1024)} МБ",
            )
    if not body:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Файл пустой",
        )
    return bytes(body)


async def save_uploaded_image(
    request: Request,
    *,
    actor_id: int,
    audit: AdminAuditService,
) -> ImageUploadView:
    settings = request.app.state.settings
    data = await read_image_body(request, settings.media_max_image_bytes)
    try:
        filename, image_format = await asyncio.to_thread(
            store_image,
            data,
            Path(settings.media_upload_dir),
        )
    except ValueError as error:
        raise HTTPException(
            status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
            detail=str(error),
        ) from error
    await audit.record(
        actor_id=actor_id,
        action="media.image.upload",
        entity_type="media_image",
        entity_id=filename,
        details={"content_type": image_format.content_type, "size_bytes": len(data)},
    )
    return ImageUploadView(
        url=f"{settings.media_public_base_url.rstrip('/')}/{filename}",
        content_type=image_format.content_type,
        size_bytes=len(data),
    )


@router.post(
    "/api/v1/admin/media/images",
    response_model=ImageUploadView,
    status_code=status.HTTP_201_CREATED,
)
async def upload_admin_image(
    request: Request,
    user: CurrentUser,
    audit: Annotated[AdminAuditService, Depends(get_audit_service)],
) -> ImageUploadView:
    if not (
        has_permission(
            user,
            "content.write",
            ResourceScope(community_id=1),
        )
        or has_permission(
            user,
            "mentorship.manage",
            ResourceScope(community_id=1),
        )
        or has_permission_in_any_scope(user, "events.write")
    ):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Forbidden")
    return await save_uploaded_image(request, actor_id=user.id, audit=audit)


@router.post(
    "/api/v1/cms/media/images",
    response_model=ImageUploadView,
    status_code=status.HTTP_201_CREATED,
)
async def upload_cms_image(
    request: Request,
    actor_id: CmsMentorActorId,
    audit: Annotated[AdminAuditService, Depends(get_audit_service)],
) -> ImageUploadView:
    return await save_uploaded_image(request, actor_id=actor_id, audit=audit)


@router.get("/uploads/{filename}", include_in_schema=False)
async def get_uploaded_image(filename: str, request: Request) -> FileResponse:
    if not SAFE_IMAGE_NAME.fullmatch(filename):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND)
    image_path = Path(request.app.state.settings.media_upload_dir) / filename
    if not image_path.is_file():
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND)
    extension = filename.rsplit(".", 1)[-1]
    return FileResponse(
        image_path,
        media_type=MEDIA_TYPES[extension],
        headers={"Content-Disposition": "inline"},
    )
