from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status

from community.knowledge import (
    ArticleType,
    KnowledgeArticle,
    KnowledgeArticleSummary,
    KnowledgeSection,
    KnowledgeService,
    Subscription,
    SubscriptionTarget,
)
from community.notifications import CommunityNotificationService
from web.dependencies import (
    CurrentUser,
    get_knowledge_service,
    get_notification_service,
)


router = APIRouter(prefix="/api/v1", tags=["knowledge"])


@router.get("/knowledge/sections", response_model=list[KnowledgeSection])
async def sections(
    user: CurrentUser,
    service: Annotated[KnowledgeService, Depends(get_knowledge_service)],
    community_id: int = Query(default=1, gt=0),
) -> list[KnowledgeSection]:
    return await service.repository.list_sections(community_id=community_id)


@router.get("/knowledge/articles", response_model=list[KnowledgeArticleSummary])
async def articles(
    user: CurrentUser,
    service: Annotated[KnowledgeService, Depends(get_knowledge_service)],
    community_id: int = Query(default=1, gt=0),
    section: str | None = Query(default=None, max_length=80),
    article_type: ArticleType | None = None,
    query: str | None = Query(default=None, max_length=100),
) -> list[KnowledgeArticleSummary]:
    return await service.repository.list_articles(
        user_id=user.id,
        community_id=community_id,
        section_slug=section,
        article_type=article_type,
        query=query,
    )


@router.get("/knowledge/articles/{article_id}", response_model=KnowledgeArticle)
async def article(
    article_id: int,
    user: CurrentUser,
    service: Annotated[KnowledgeService, Depends(get_knowledge_service)],
) -> KnowledgeArticle:
    result = await service.repository.get_article(
        article_id=article_id, user_id=user.id
    )
    if result is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Article not found"
        )
    return result


@router.get("/knowledge/article-by-slug/{article_slug}", response_model=KnowledgeArticle)
async def article_by_slug(
    article_slug: str,
    user: CurrentUser,
    service: Annotated[KnowledgeService, Depends(get_knowledge_service)],
    community_id: int = Query(default=1, gt=0),
) -> KnowledgeArticle:
    result = await service.repository.get_article_by_slug(
        article_slug=article_slug,
        user_id=user.id,
        community_id=community_id,
    )
    if result is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Article not found")
    return result


@router.put(
    "/subscriptions/{target_type}/{target_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    response_class=Response,
    response_model=None,
)
async def subscribe(
    target_type: SubscriptionTarget,
    target_id: int,
    user: CurrentUser,
    service: Annotated[KnowledgeService, Depends(get_knowledge_service)],
    notifications: Annotated[
        CommunityNotificationService, Depends(get_notification_service)
    ],
) -> None:
    if not await service.repository.set_subscription(
        user_id=user.id,
        target_type=target_type,
        target_id=target_id,
        subscribed=True,
    ):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Target not found"
        )
    if target_type == "series":
        await notifications.schedule_series_reminders(target_id, user.id)


@router.delete(
    "/subscriptions/{target_type}/{target_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    response_class=Response,
    response_model=None,
)
async def unsubscribe(
    target_type: SubscriptionTarget,
    target_id: int,
    user: CurrentUser,
    service: Annotated[KnowledgeService, Depends(get_knowledge_service)],
    notifications: Annotated[
        CommunityNotificationService, Depends(get_notification_service)
    ],
) -> None:
    await service.repository.set_subscription(
        user_id=user.id,
        target_type=target_type,
        target_id=target_id,
        subscribed=False,
    )
    if target_type == "series":
        await notifications.cancel_series_reminders(target_id, user.id)


@router.get("/me/subscriptions", response_model=list[Subscription])
async def my_subscriptions(
    user: CurrentUser,
    service: Annotated[KnowledgeService, Depends(get_knowledge_service)],
) -> list[Subscription]:
    return await service.repository.list_subscriptions(user_id=user.id)
