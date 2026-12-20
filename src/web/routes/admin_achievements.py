from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Response, status

from community.access import ResourceScope, has_permission
from community.achievements import (
    AchievementAward,
    AchievementAwardDetails,
    AchievementAwardRequest,
    AchievementCreate,
    AchievementUpdate,
    AchievementView,
)
from community.attendance import UserLookup
from repositories.community import PostgresAchievementRepository
from services.audit import AdminAuditService
from web.dependencies import CurrentUser, get_achievement_repository, get_audit_service


router = APIRouter(prefix="/api/v1/admin/achievements", tags=["admin-achievements"])


def require(user: CurrentUser, permission: str, community_id: int) -> None:
    if not has_permission(user, permission, ResourceScope(community_id=community_id)):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Forbidden")


@router.get("", response_model=list[AchievementView])
async def list_achievements(
    user: CurrentUser,
    repository: Annotated[
        PostgresAchievementRepository, Depends(get_achievement_repository)
    ],
    community_id: int = 1,
) -> list[AchievementView]:
    require(user, "content.write", community_id)
    return await repository.list(community_id)


@router.post("", response_model=AchievementView, status_code=status.HTTP_201_CREATED)
async def create_achievement(
    payload: AchievementCreate,
    user: CurrentUser,
    repository: Annotated[
        PostgresAchievementRepository, Depends(get_achievement_repository)
    ],
    audit: Annotated[AdminAuditService, Depends(get_audit_service)],
) -> AchievementView:
    require(user, "content.write", payload.community_id)
    try:
        result = await repository.create(payload)
    except ValueError as error:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail=str(error)
        ) from error
    await audit.record(
        actor_id=user.id,
        action="achievement.created",
        entity_type="achievement",
        entity_id=str(result.id),
    )
    return result


@router.patch("/{achievement_id}", response_model=AchievementView)
async def update_achievement(
    achievement_id: int,
    payload: AchievementUpdate,
    user: CurrentUser,
    repository: Annotated[
        PostgresAchievementRepository, Depends(get_achievement_repository)
    ],
) -> AchievementView:
    current = await repository.get(achievement_id)
    if current is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Not found")
    require(user, "content.write", current.community_id)
    try:
        result = await repository.update(achievement_id, payload)
    except ValueError as error:
        error_message = str(error).lower()
        detail = (
            "Нельзя отключить уровни: участникам уже выдавали второй уровень или выше"
            if "level-free" in error_message
            else "Нельзя удалить уровень, который уже выдан участникам"
            if "already awarded" in error_message
            else "У ачивки должен остаться хотя бы один уровень"
        )
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail=detail
        ) from error
    assert result is not None
    return result


@router.post("/{achievement_id}/awards", response_model=AchievementAward)
async def award_achievement(
    achievement_id: int,
    payload: AchievementAwardRequest,
    user: CurrentUser,
    repository: Annotated[
        PostgresAchievementRepository, Depends(get_achievement_repository)
    ],
    audit: Annotated[AdminAuditService, Depends(get_audit_service)],
) -> AchievementAward:
    current = await repository.get(achievement_id)
    if current is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Not found")
    require(user, "points.manage", current.community_id)
    try:
        result = await repository.award(
            achievement_id=achievement_id,
            user_id=payload.user_id,
            actor_id=user.id,
            reason=payload.reason,
        )
    except ValueError as error:
        error_message = str(error).lower()
        detail = (
            "Эта ачивка уже выдана пользователю"
            if "already awarded" in error_message
            else "У пользователя уже максимальный уровень этой ачивки"
            if "maximum" in error_message
            else "У ачивки не настроен первый уровень"
        )
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail=detail
        ) from error
    if result is None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail="Achievement is not published"
        )
    await audit.record(
        actor_id=user.id,
        action=(
            "achievement.promoted"
            if result.action == "promoted"
            else "achievement.awarded"
        ),
        entity_type="achievement_award",
        entity_id=str(result.id),
        details={
            "user_id": payload.user_id,
            "level": result.current_level,
            "reason": payload.reason,
        },
    )
    return result


@router.get("/users", response_model=list[UserLookup])
async def search_achievement_users(
    query: str,
    user: CurrentUser,
    repository: Annotated[
        PostgresAchievementRepository, Depends(get_achievement_repository)
    ],
) -> list[UserLookup]:
    require(user, "points.manage", 1)
    return await repository.search_users(query)


@router.get(
    "/users/{user_id}/awards", response_model=list[AchievementAwardDetails]
)
async def list_user_achievement_awards(
    user_id: int,
    user: CurrentUser,
    repository: Annotated[
        PostgresAchievementRepository, Depends(get_achievement_repository)
    ],
) -> list[AchievementAwardDetails]:
    require(user, "points.manage", 1)
    return await repository.list_user_awards(user_id)


@router.delete(
    "/awards/{award_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    response_class=Response,
    response_model=None,
)
async def revoke_award(
    award_id: int,
    user: CurrentUser,
    repository: Annotated[
        PostgresAchievementRepository, Depends(get_achievement_repository)
    ],
    audit: Annotated[AdminAuditService, Depends(get_audit_service)],
) -> None:
    community_id = await repository.get_award_community_id(award_id)
    if community_id is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Not found")
    require(user, "points.manage", community_id)
    if not await repository.revoke(award_id, user.id):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Not found")
    await audit.record(
        actor_id=user.id,
        action="achievement.revoked",
        entity_type="achievement_award",
        entity_id=str(award_id),
    )
