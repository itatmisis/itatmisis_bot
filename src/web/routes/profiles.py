from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status

from community.directory import PublicMemberProfile
from community.models import PublicProfile
from community.profiles import ProfileUpdate, ProfileVisibilityDecision, PublicAchievement
from repositories.community import PostgresDirectoryRepository, PostgresProfileRepository
from web.dependencies import (
    CurrentUser,
    get_directory_repository,
    get_profile_repository,
)


router = APIRouter(prefix="/api/v1", tags=["profiles"])


@router.patch("/me/profile", response_model=PublicProfile)
async def update_profile(
    payload: ProfileUpdate,
    user: CurrentUser,
    repository: Annotated[PostgresProfileRepository, Depends(get_profile_repository)],
) -> PublicProfile:
    return await repository.update(user_id=user.id, payload=payload)


@router.post("/me/profile/visibility", response_model=PublicProfile)
async def decide_profile_visibility(
    payload: ProfileVisibilityDecision,
    user: CurrentUser,
    repository: Annotated[PostgresProfileRepository, Depends(get_profile_repository)],
) -> PublicProfile:
    return await repository.decide_visibility(
        user_id=user.id,
        public_profile=payload.public_profile,
        source="mini_app_onboarding",
    )


@router.get("/me/achievements", response_model=list[PublicAchievement])
async def my_achievements(
    user: CurrentUser,
    repository: Annotated[PostgresProfileRepository, Depends(get_profile_repository)],
) -> list[PublicAchievement]:
    return await repository.list_achievements(user.id)


@router.get("/profiles/{user_id}", response_model=PublicMemberProfile)
async def public_profile_compatibility_alias(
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
