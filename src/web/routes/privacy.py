from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status

from community.access import ResourceScope, has_permission
from community.privacy import (
    PrivacyRequestCreate,
    PrivacyRequestReview,
    PrivacyRequestView,
)
from repositories.community.privacy import PostgresPrivacyRepository
from services.audit import AdminAuditService
from web.dependencies import (
    CurrentUser,
    SessionUser,
    get_audit_service,
    get_privacy_repository,
)


router = APIRouter(prefix="/api/v1", tags=["privacy"])


@router.get("/me/privacy-requests", response_model=list[PrivacyRequestView])
async def my_requests(
    user: SessionUser,
    repository: Annotated[PostgresPrivacyRepository, Depends(get_privacy_repository)],
) -> list[PrivacyRequestView]:
    return await repository.list_user(user_id=user.id)


@router.post(
    "/me/privacy-requests",
    response_model=PrivacyRequestView,
    status_code=status.HTTP_201_CREATED,
)
async def create_request(
    payload: PrivacyRequestCreate,
    user: SessionUser,
    repository: Annotated[PostgresPrivacyRepository, Depends(get_privacy_repository)],
) -> PrivacyRequestView:
    if (
        payload.request_type == "attendance_appeal"
        and not user.personal_data_consent.accepted
    ):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Personal data consent required",
        )
    try:
        return await repository.create(
            user_id=user.id,
            request_type=payload.request_type,
            subject_id=payload.subject_id,
            request_message=payload.request_message,
        )
    except ValueError as error:
        raise HTTPException(status_code=409, detail=str(error)) from error


def require_privacy_permission(user: CurrentUser) -> None:
    if not has_permission(
        user, "privacy.manage", ResourceScope(community_id=1)
    ):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Forbidden")


@router.get(
    "/admin/privacy-requests", response_model=list[PrivacyRequestView]
)
async def admin_requests(
    user: CurrentUser,
    repository: Annotated[PostgresPrivacyRepository, Depends(get_privacy_repository)],
) -> list[PrivacyRequestView]:
    require_privacy_permission(user)
    return await repository.list_admin()


@router.patch(
    "/admin/privacy-requests/{request_id}", response_model=PrivacyRequestView
)
async def review_request(
    request_id: int,
    payload: PrivacyRequestReview,
    user: CurrentUser,
    repository: Annotated[PostgresPrivacyRepository, Depends(get_privacy_repository)],
    audit: Annotated[AdminAuditService, Depends(get_audit_service)],
) -> PrivacyRequestView:
    require_privacy_permission(user)
    result = await repository.review(
        request_id=request_id,
        status=payload.status,
        resolution_note=payload.resolution_note,
        actor_id=user.id,
    )
    if result is None:
        raise HTTPException(status_code=404, detail="Privacy request not found")
    await audit.record(
        actor_id=user.id,
        action=f"privacy_request.{payload.status}",
        entity_type="privacy_request",
        entity_id=str(request_id),
        details={"request_type": result.request_type, "user_id": result.user_id},
    )
    return result
