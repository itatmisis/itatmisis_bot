from __future__ import annotations

import logging
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status

from community.access import ResourceScope, has_permission
from community.feedback import FeedbackCreate, FeedbackReview, FeedbackView
from repositories.community.feedback import PostgresFeedbackRepository
from services.audit import AdminAuditService
from web.dependencies import CurrentUser, get_audit_service, get_feedback_repository


router = APIRouter(prefix="/api/v1", tags=["feedback"])
logger = logging.getLogger(__name__)


@router.post(
    "/me/feedback",
    response_model=FeedbackView,
    status_code=status.HTTP_201_CREATED,
)
async def create_feedback(
    payload: FeedbackCreate,
    user: CurrentUser,
    repository: Annotated[
        PostgresFeedbackRepository,
        Depends(get_feedback_repository),
    ],
) -> FeedbackView:
    if payload.event_id is not None and not await repository.can_submit_event_feedback(
        event_id=payload.event_id,
        user_id=user.id,
    ):
        logger.info("event_feedback outcome=access_denied event_id=%s", payload.event_id)
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Event feedback is unavailable for this account",
        )
    feedback = await repository.create(
        user_id=user.id,
        feedback_type=payload.feedback_type,
        message=payload.message,
        event_id=payload.event_id,
        ratings=payload.ratings,
    )
    if payload.event_id is not None:
        logger.info("event_feedback outcome=saved event_id=%s", payload.event_id)
    return feedback


def require_feedback_permission(user: CurrentUser) -> None:
    if not has_permission(user, "privacy.manage", ResourceScope(community_id=1)):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Forbidden")


@router.get("/admin/feedback", response_model=list[FeedbackView])
async def admin_feedback(
    user: CurrentUser,
    repository: Annotated[
        PostgresFeedbackRepository,
        Depends(get_feedback_repository),
    ],
) -> list[FeedbackView]:
    require_feedback_permission(user)
    return await repository.list_admin()


@router.patch("/admin/feedback/{feedback_id}", response_model=FeedbackView)
async def review_feedback(
    feedback_id: int,
    payload: FeedbackReview,
    user: CurrentUser,
    repository: Annotated[
        PostgresFeedbackRepository,
        Depends(get_feedback_repository),
    ],
    audit: Annotated[AdminAuditService, Depends(get_audit_service)],
) -> FeedbackView:
    require_feedback_permission(user)
    result = await repository.review(
        feedback_id=feedback_id,
        status=payload.status,
        resolution_note=payload.resolution_note,
        actor_id=user.id,
    )
    if result is None:
        raise HTTPException(status_code=404, detail="Feedback not found")
    await audit.record(
        actor_id=user.id,
        action=f"user_feedback.{payload.status}",
        entity_type="user_feedback",
        entity_id=str(feedback_id),
        details={"feedback_type": result.feedback_type, "user_id": result.user_id},
    )
    return result
