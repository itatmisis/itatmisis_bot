from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Response, status

from community.access import ResourceScope, has_permission
from community.onboarding import (
    OnboardingAdminDashboard,
    OnboardingChallengeUpdate,
    OnboardingProgress,
    PrepareOnboardingStands,
    PreparedOnboardingStands,
)
from repositories.community import PostgresOnboardingRepository
from services.audit import AdminAuditService
from web.dependencies import CurrentUser, get_audit_service, get_onboarding_repository


router = APIRouter(prefix="/api/v1/me/onboarding", tags=["onboarding"])
admin_router = APIRouter(prefix="/api/v1/admin/onboarding", tags=["admin-onboarding"])


def require_onboarding_manager(user: CurrentUser, community_id: int = 1) -> None:
    if not has_permission(
        user,
        "onboarding.manage",
        ResourceScope(community_id=community_id),
    ):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Forbidden")


@router.get("", response_model=OnboardingProgress | None)
async def my_onboarding(
    user: CurrentUser,
    repository: Annotated[
        PostgresOnboardingRepository, Depends(get_onboarding_repository)
    ],
) -> OnboardingProgress | None:
    return await repository.get_progress(user_id=user.id)


@router.post("/article-views/{article_id}", response_model=OnboardingProgress | None)
async def record_article_view(
    article_id: int,
    user: CurrentUser,
    repository: Annotated[
        PostgresOnboardingRepository, Depends(get_onboarding_repository)
    ],
) -> OnboardingProgress | None:
    return await repository.record_article_view(
        user_id=user.id,
        article_id=article_id,
    )


@admin_router.get("", response_model=OnboardingAdminDashboard | None)
async def onboarding_dashboard(
    user: CurrentUser,
    repository: Annotated[
        PostgresOnboardingRepository, Depends(get_onboarding_repository)
    ],
    community_id: int = 1,
) -> OnboardingAdminDashboard | None:
    require_onboarding_manager(user, community_id)
    return await repository.admin_dashboard(community_id=community_id)


@admin_router.patch("/{challenge_id}", response_model=OnboardingAdminDashboard)
async def update_onboarding_challenge(
    challenge_id: int,
    payload: OnboardingChallengeUpdate,
    user: CurrentUser,
    repository: Annotated[
        PostgresOnboardingRepository, Depends(get_onboarding_repository)
    ],
    audit: Annotated[AdminAuditService, Depends(get_audit_service)],
) -> OnboardingAdminDashboard:
    require_onboarding_manager(user)
    try:
        updated = await repository.update_challenge(
            challenge_id=challenge_id,
            payload=payload,
        )
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error
    if not updated:
        raise HTTPException(status_code=404, detail="Challenge not found")
    await audit.record(
        actor_id=user.id,
        action="onboarding.challenge_updated",
        entity_type="onboarding_challenge",
        entity_id=str(challenge_id),
        details={"fields": sorted(payload.model_fields_set)},
    )
    dashboard = await repository.admin_dashboard()
    if dashboard is None:
        raise HTTPException(status_code=404, detail="Challenge not found")
    return dashboard


@admin_router.post(
    "/{challenge_id}/stands/prepare",
    response_model=PreparedOnboardingStands,
)
async def prepare_onboarding_stands(
    challenge_id: int,
    payload: PrepareOnboardingStands,
    user: CurrentUser,
    repository: Annotated[
        PostgresOnboardingRepository, Depends(get_onboarding_repository)
    ],
    audit: Annotated[AdminAuditService, Depends(get_audit_service)],
) -> PreparedOnboardingStands:
    require_onboarding_manager(user)
    try:
        result = await repository.prepare_stands(
            challenge_id=challenge_id,
            payload=payload,
            actor_id=user.id,
        )
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error
    await audit.record(
        actor_id=user.id,
        action="onboarding.stands_prepared",
        entity_type="onboarding_challenge",
        entity_id=str(challenge_id),
        details={
            "created_event_ids": result.created_event_ids,
            "existing_event_ids": result.existing_event_ids,
        },
    )
    return result


@admin_router.post(
    "/{challenge_id}/participants/{user_id}/reward",
    status_code=status.HTTP_204_NO_CONTENT,
    response_class=Response,
    response_model=None,
)
async def issue_onboarding_reward(
    challenge_id: int,
    user_id: int,
    user: CurrentUser,
    repository: Annotated[
        PostgresOnboardingRepository, Depends(get_onboarding_repository)
    ],
    audit: Annotated[AdminAuditService, Depends(get_audit_service)],
) -> None:
    require_onboarding_manager(user)
    if not await repository.set_reward_issued(
        challenge_id=challenge_id,
        user_id=user_id,
        actor_id=user.id,
        issued=True,
    ):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Participant has not completed the route",
        )
    await audit.record(
        actor_id=user.id,
        action="onboarding.reward_issued",
        entity_type="onboarding_participant",
        entity_id=f"{challenge_id}:{user_id}",
        details={"participant_user_id": user_id},
    )


@admin_router.delete(
    "/{challenge_id}/participants/{user_id}/reward",
    status_code=status.HTTP_204_NO_CONTENT,
    response_class=Response,
    response_model=None,
)
async def revoke_onboarding_reward_mark(
    challenge_id: int,
    user_id: int,
    user: CurrentUser,
    repository: Annotated[
        PostgresOnboardingRepository, Depends(get_onboarding_repository)
    ],
    audit: Annotated[AdminAuditService, Depends(get_audit_service)],
) -> None:
    require_onboarding_manager(user)
    if not await repository.set_reward_issued(
        challenge_id=challenge_id,
        user_id=user_id,
        actor_id=None,
        issued=False,
    ):
        raise HTTPException(status_code=404, detail="Reward mark not found")
    await audit.record(
        actor_id=user.id,
        action="onboarding.reward_mark_removed",
        entity_type="onboarding_participant",
        entity_id=f"{challenge_id}:{user_id}",
        details={"participant_user_id": user_id},
    )
