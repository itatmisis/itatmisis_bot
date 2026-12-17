from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, status

from community.collaboration import (
    CAN_HELP_WITH_OPTIONS,
    LOOKING_FOR_OPTIONS,
    CollaborationFacets,
)
from community.directory import ClubPageMember, PublicMemberProfile, PublicMemberSummary
from repositories.community import PostgresDirectoryRepository
from web.dependencies import CurrentUser, get_directory_repository


router = APIRouter(prefix="/api/v1", tags=["member-directory"])


@router.get("/members", response_model=list[PublicMemberSummary])
async def search_members(
    user: CurrentUser,
    repository: Annotated[
        PostgresDirectoryRepository, Depends(get_directory_repository)
    ],
    query: str = Query(default="", max_length=100),
    looking_for: str = Query(default="", max_length=64),
    can_help_with: str = Query(default="", max_length=64),
    limit: int = Query(default=30, ge=1, le=50),
) -> list[PublicMemberSummary]:
    if looking_for and looking_for not in LOOKING_FOR_OPTIONS:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Unknown looking_for filter",
        )
    if can_help_with and can_help_with not in CAN_HELP_WITH_OPTIONS:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Unknown can_help_with filter",
        )
    return await repository.search_public(
        query=query,
        viewer_user_id=user.id,
        looking_for=looking_for,
        can_help_with=can_help_with,
        limit=limit,
    )


@router.get("/members/facets", response_model=CollaborationFacets)
async def member_facets(
    user: CurrentUser,
    repository: Annotated[
        PostgresDirectoryRepository, Depends(get_directory_repository)
    ],
) -> CollaborationFacets:
    return await repository.collaboration_facets(user.id)


@router.get("/members/{user_id}", response_model=PublicMemberProfile)
async def member_profile(
    user_id: int,
    user: CurrentUser,
    repository: Annotated[
        PostgresDirectoryRepository, Depends(get_directory_repository)
    ],
) -> PublicMemberProfile:
    result = await repository.get_public(user_id)
    if result is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Not found")
    return result


@router.get("/clubs/{club_id}/members", response_model=list[ClubPageMember])
async def club_members(
    club_id: int,
    user: CurrentUser,
    repository: Annotated[
        PostgresDirectoryRepository, Depends(get_directory_repository)
    ],
) -> list[ClubPageMember]:
    if await repository.club_community_id(club_id) is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Club not found"
        )
    return await repository.list_public_club_members(club_id)
