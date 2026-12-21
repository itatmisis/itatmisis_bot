from __future__ import annotations

from typing import Annotated, Literal
import csv
from io import StringIO

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status

from community.access import ResourceScope, has_permission
from community.models import AuthenticatedUser
from community.roles import (
    AdminUserSummary,
    RoleAssignmentView,
    RoleGrant,
    RoleReviewCreate,
    RoleReviewStatus,
)
from repositories.community import PostgresRoleRepository
from services.audit import AdminAuditService
from web.dependencies import CurrentUser, get_audit_service, get_role_repository


router = APIRouter(prefix="/api/v1/admin/roles", tags=["admin-roles"])


def is_platform_owner(user: AuthenticatedUser) -> bool:
    return any(
        role.role == "owner" and role.scope_type == "platform" and role.scope_id is None
        for role in user.roles
    )


def is_access_admin(user: AuthenticatedUser) -> bool:
    return is_platform_owner(user) or any(
        role.role == "platform_admin"
        and role.scope_type == "platform"
        and role.scope_id is None
        for role in user.roles
    )


def require_access_admin(user: AuthenticatedUser) -> None:
    if not is_access_admin(user):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Forbidden")


def require_platform_owner(user: AuthenticatedUser) -> None:
    if not is_platform_owner(user):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only a platform owner can revoke legacy bot access",
        )


@router.get("/reviews/status", response_model=RoleReviewStatus)
async def role_review_status(
    user: CurrentUser,
    repository: Annotated[PostgresRoleRepository, Depends(get_role_repository)],
    community_id: int = 1,
) -> RoleReviewStatus:
    if is_access_admin(user):
        return await repository.review_status(community_id=community_id)
    if not has_permission(user, "audit.read", ResourceScope(community_id=community_id)):
        raise HTTPException(status_code=403, detail="Forbidden")
    result = await repository.review_status(community_id=community_id)
    # Construct from an allowlist: no reviewer identity or free-text note.
    return RoleReviewStatus(
        community_id=result.community_id, active_assignment_count=result.active_assignment_count,
        last_reviewed_at=result.last_reviewed_at,
    )


@router.post("/reviews", response_model=RoleReviewStatus)
async def record_role_review(
    payload: RoleReviewCreate,
    user: CurrentUser,
    repository: Annotated[PostgresRoleRepository, Depends(get_role_repository)],
    audit: Annotated[AdminAuditService, Depends(get_audit_service)],
    community_id: int = 1,
) -> RoleReviewStatus:
    require_access_admin(user)
    result = await repository.record_review(
        community_id=community_id,
        actor_id=user.id,
        note=payload.note,
    )
    await audit.record(
        actor_id=user.id,
        action="roles.reviewed",
        entity_type="community",
        entity_id=str(community_id),
        details={"active_assignment_count": result.active_assignment_count},
    )
    return result


@router.get("/export.csv", response_class=Response)
async def export_roles(
    user: CurrentUser,
    repository: Annotated[PostgresRoleRepository, Depends(get_role_repository)],
    audit: Annotated[AdminAuditService, Depends(get_audit_service)],
    scope_type: Literal[
        "platform", "community", "campaign", "series", "event", "club"
    ] | None = None,
    scope_id: int | None = Query(default=None, gt=0),
) -> Response:
    require_access_admin(user)
    if scope_id is not None and scope_type is None:
        raise HTTPException(status_code=400, detail="scope_type is required")
    rows = await repository.export_assignments(
        scope_type=scope_type,
        scope_id=scope_id,
    )
    output = StringIO(newline="")
    writer = csv.writer(output)
    writer.writerow(
        [
            "assignment_id", "user_id", "display_name", "username",
            "role", "scope_type", "scope_id", "granted_by",
        ]
    )
    for row in rows:
        safe_name = str(row["display_name"])
        if safe_name.startswith(("=", "+", "-", "@")):
            safe_name = "'" + safe_name
        writer.writerow(
            [
                row["id"], row["user_id"], safe_name,
                row["username"] or "", row["role"], row["scope_type"],
                row["scope_id"] or "", row["granted_by"] or "",
            ]
        )
    await audit.record(
        actor_id=user.id,
        action="roles.exported",
        entity_type="community_role_assignment",
        entity_id=scope_type or "all",
        details={"scope_id": scope_id, "count": len(rows)},
    )
    return Response(
        content="\ufeff" + output.getvalue(),
        media_type="text/csv; charset=utf-8",
        headers={
            "Content-Disposition": "attachment; filename=itam-roles.csv",
            "X-Content-Type-Options": "nosniff",
        },
    )


@router.get("/users", response_model=list[AdminUserSummary])
async def search_users(
    user: CurrentUser,
    repository: Annotated[PostgresRoleRepository, Depends(get_role_repository)],
    query: str = Query(default="", max_length=128),
) -> list[AdminUserSummary]:
    require_access_admin(user)
    return [
        item.model_copy(update={"is_current": item.id == user.id})
        for item in await repository.search_users(query)
    ]


@router.post("", response_model=RoleAssignmentView, status_code=status.HTTP_201_CREATED)
async def grant_role(
    payload: RoleGrant,
    user: CurrentUser,
    repository: Annotated[PostgresRoleRepository, Depends(get_role_repository)],
    audit: Annotated[AdminAuditService, Depends(get_audit_service)],
) -> RoleAssignmentView:
    require_access_admin(user)
    if (
        payload.role in {"owner", "platform_admin"} or payload.scope_type == "platform"
    ) and not is_platform_owner(user):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only a platform owner can grant platform-wide access",
        )
    try:
        result = await repository.grant(payload, user.id)
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error
    await audit.record(
        actor_id=user.id,
        action="role.granted",
        entity_type="community_role_assignment",
        entity_id=str(result.id),
        details=payload.model_dump(),
    )
    return result


@router.delete(
    "/users/{user_id}/legacy-rights/{right_name}",
    status_code=status.HTTP_204_NO_CONTENT,
    response_class=Response,
    response_model=None,
)
async def revoke_legacy_right(
    user_id: int,
    right_name: str,
    user: CurrentUser,
    repository: Annotated[PostgresRoleRepository, Depends(get_role_repository)],
    audit: Annotated[AdminAuditService, Depends(get_audit_service)],
) -> None:
    require_platform_owner(user)
    if user_id == user.id:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="You cannot revoke your own legacy access",
        )
    if not await repository.revoke_legacy_right(user_id, right_name):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Not found")
    await audit.record(
        actor_id=user.id,
        action="role.legacy_right_revoked",
        entity_type="telegram_user",
        entity_id=str(user_id),
        details={"right": right_name},
    )


@router.delete(
    "/users/{user_id}/legacy-admin",
    status_code=status.HTTP_204_NO_CONTENT,
    response_class=Response,
    response_model=None,
)
async def revoke_legacy_admin(
    user_id: int,
    user: CurrentUser,
    repository: Annotated[PostgresRoleRepository, Depends(get_role_repository)],
    audit: Annotated[AdminAuditService, Depends(get_audit_service)],
) -> None:
    require_platform_owner(user)
    if user_id == user.id:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="You cannot revoke your own legacy access",
        )
    removed = await repository.revoke_legacy_admin(user_id)
    if removed is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Not found")
    await audit.record(
        actor_id=user.id,
        action="role.legacy_admin_revoked",
        entity_type="telegram_user",
        entity_id=str(user_id),
        details=removed,
    )


@router.delete(
    "/{assignment_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    response_class=Response,
    response_model=None,
)
async def revoke_role(
    assignment_id: int,
    user: CurrentUser,
    repository: Annotated[PostgresRoleRepository, Depends(get_role_repository)],
    audit: Annotated[AdminAuditService, Depends(get_audit_service)],
) -> None:
    require_access_admin(user)
    current = await repository.get(assignment_id)
    if current is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Not found")
    if current.role in {"owner", "platform_admin"} and not is_platform_owner(user):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Forbidden")
    if current.user_id == user.id and current.role in {"owner", "platform_admin"}:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="You cannot revoke your own platform-wide access",
        )
    try:
        removed = await repository.revoke(assignment_id)
    except ValueError as error:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(error),
        ) from error
    if removed is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Not found")
    await audit.record(
        actor_id=user.id,
        action="role.revoked",
        entity_type="community_role_assignment",
        entity_id=str(assignment_id),
        details={"user_id": removed.user_id, "role": removed.role},
    )
