from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status

from community.access import ResourceScope, allowed_club_ids, has_permission
from community.directory import (
    AdminClubPageMember,
    ClubMemberCandidate,
    ClubMemberUpsert,
)
from repositories.community import PostgresDirectoryRepository
from services.audit import AdminAuditService
from web.dependencies import (
    CurrentUser,
    get_audit_service,
    get_directory_repository,
)


router = APIRouter(prefix="/api/v1/admin/clubs", tags=["admin-club-pages"])


async def require_club_permission(
    *,
    user: CurrentUser,
    repository: PostgresDirectoryRepository,
    club_id: int,
) -> int:
    community_id = await repository.club_community_id(club_id)
    if community_id is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Club not found"
        )
    if not has_permission(
        user,
        "content.write",
        ResourceScope(community_id=community_id, club_id=club_id),
    ):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Forbidden")
    return community_id


@router.get("/users", response_model=list[ClubMemberCandidate])
async def search_club_member_candidates(
    user: CurrentUser,
    repository: Annotated[
        PostgresDirectoryRepository, Depends(get_directory_repository)
    ],
    query: str = Query(default="", max_length=100),
    community_id: int = Query(default=1, gt=0),
    limit: int = 15,
) -> list[ClubMemberCandidate]:
    broad = has_permission(
        user, "content.write", ResourceScope(community_id=community_id)
    )
    scoped = allowed_club_ids(user, "content.write", community_id=community_id)
    if not broad and not scoped:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Forbidden")
    normalized = query.strip().lstrip("@")
    if not normalized or (not normalized.isdigit() and len(normalized) < 3):
        return []
    return await repository.search_candidates(
        query=query,
        limit=max(1, min(limit, 15)),
    )


@router.get("/{club_id}/members", response_model=list[AdminClubPageMember])
async def list_club_members(
    club_id: int,
    user: CurrentUser,
    repository: Annotated[
        PostgresDirectoryRepository, Depends(get_directory_repository)
    ],
) -> list[AdminClubPageMember]:
    await require_club_permission(user=user, repository=repository, club_id=club_id)
    return await repository.list_admin_club_members(club_id)


@router.put("/{club_id}/members/{user_id}", response_model=AdminClubPageMember)
async def upsert_club_member(
    club_id: int,
    user_id: int,
    payload: ClubMemberUpsert,
    user: CurrentUser,
    repository: Annotated[
        PostgresDirectoryRepository, Depends(get_directory_repository)
    ],
    audit: Annotated[AdminAuditService, Depends(get_audit_service)],
) -> AdminClubPageMember:
    await require_club_permission(user=user, repository=repository, club_id=club_id)
    if payload.user_id != user_id:
        raise HTTPException(status_code=400, detail="user_id does not match path")
    try:
        result = await repository.upsert_club_member(
            club_id=club_id,
            payload=payload,
            actor_id=user.id,
        )
    except ValueError as error:
        raise HTTPException(status_code=404, detail=str(error)) from error
    await audit.record(
        actor_id=user.id,
        action="club_page_member.saved",
        entity_type="club",
        entity_id=str(club_id),
        details={
            "member_user_id": user_id,
            "title": result.title,
            "sort_order": result.sort_order,
        },
    )
    return result


@router.delete(
    "/{club_id}/members/{user_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    response_class=Response,
    response_model=None,
)
async def remove_club_member(
    club_id: int,
    user_id: int,
    user: CurrentUser,
    repository: Annotated[
        PostgresDirectoryRepository, Depends(get_directory_repository)
    ],
    audit: Annotated[AdminAuditService, Depends(get_audit_service)],
) -> None:
    await require_club_permission(user=user, repository=repository, club_id=club_id)
    if not await repository.remove_club_member(club_id=club_id, user_id=user_id):
        raise HTTPException(status_code=404, detail="Club member not found")
    await audit.record(
        actor_id=user.id,
        action="club_page_member.removed",
        entity_type="club",
        entity_id=str(club_id),
        details={"member_user_id": user_id},
    )
