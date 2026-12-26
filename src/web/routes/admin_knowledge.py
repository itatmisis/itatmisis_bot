from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status

from community.access import (
    ResourceScope,
    allowed_club_ids,
    can_use_club_attribution,
    has_permission,
    has_permission_in_any_scope,
)
from community.analyst import UnpublishedArticleAudit
from community.knowledge import (
    KnowledgeArticle,
    KnowledgeArticleCreate,
    KnowledgeArticleSummary,
    KnowledgeArticleUpdate,
    KnowledgeSection,
    KnowledgeService,
)
from web.analyst import analyst_projection
from web.dependencies import CurrentUser, get_knowledge_service


router = APIRouter(prefix="/api/v1/admin/knowledge", tags=["admin-knowledge"])


@router.get("/sections", response_model=list[KnowledgeSection])
async def list_sections(
    user: CurrentUser,
    service: Annotated[KnowledgeService, Depends(get_knowledge_service)],
    community_id: int = 1,
) -> list[KnowledgeSection]:
    if not (
        has_permission_in_any_scope(user, "content.write")
        or has_permission(user, "audit.read", ResourceScope(community_id=community_id))
    ):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Forbidden")
    return await service.repository.list_sections(community_id=community_id, include_empty=True)


@router.get("/articles", response_model=list[KnowledgeArticleSummary | UnpublishedArticleAudit])
async def list_articles(
    user: CurrentUser,
    service: Annotated[KnowledgeService, Depends(get_knowledge_service)],
    community_id: int = 1,
) -> list[KnowledgeArticleSummary | UnpublishedArticleAudit]:
    editors = allowed_club_ids(user, "content.write", community_id=community_id)
    analysts = allowed_club_ids(user, "audit.read", community_id=community_id)
    if editors == set() and analysts == set():
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Forbidden")
    articles = await service.repository.list_articles(
        user_id=user.id,
        community_id=community_id,
        section_slug=None,
        article_type=None,
        query=None,
        include_unpublished=True,
    )
    result: list[KnowledgeArticleSummary | UnpublishedArticleAudit] = []
    for article in articles:
        club_id = article.attribution.lead_club_id
        if editors is None or (club_id is not None and club_id in editors):
            result.append(article)
        elif analysts is None or (club_id is not None and club_id in analysts):
            result.append(
                article if article.status == "published" else UnpublishedArticleAudit.from_article(article)
            )
    return result


@router.get("/articles/{article_id}", response_model=KnowledgeArticle | UnpublishedArticleAudit)
async def get_article(
    article_id: int,
    user: CurrentUser,
    service: Annotated[KnowledgeService, Depends(get_knowledge_service)],
) -> KnowledgeArticle | UnpublishedArticleAudit:
    community_id = await service.repository.get_article_community_id(article_id)
    if community_id is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Article not found")
    article = await service.repository.get_article(
        article_id=article_id,
        user_id=user.id,
        include_unpublished=True,
    )
    if article is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Article not found"
        )
    scope = ResourceScope(community_id=community_id, club_id=article.attribution.lead_club_id)
    if analyst_projection(user, scope, "content.write") and article.status != "published":
        return UnpublishedArticleAudit.from_article(article)
    return article


@router.post(
    "/articles",
    response_model=KnowledgeArticle,
    status_code=status.HTTP_201_CREATED,
)
async def create_article(
    payload: KnowledgeArticleCreate,
    user: CurrentUser,
    service: Annotated[KnowledgeService, Depends(get_knowledge_service)],
) -> KnowledgeArticle:
    community_id = await service.repository.get_section_community_id(payload.section_id)
    if community_id is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Section not found"
        )
    if not has_permission(
        user,
        "content.write",
        ResourceScope(community_id=community_id, club_id=payload.lead_club_id),
    ):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Forbidden")
    if not can_use_club_attribution(
        user,
        "content.write",
        community_id=community_id,
        lead_club_id=payload.lead_club_id,
        participating_club_ids=payload.participating_club_ids,
    ):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Forbidden")
    return await service.create_article(payload, actor_id=user.id)


@router.patch("/articles/{article_id}", response_model=KnowledgeArticle)
async def update_article(
    article_id: int,
    payload: KnowledgeArticleUpdate,
    user: CurrentUser,
    service: Annotated[KnowledgeService, Depends(get_knowledge_service)],
) -> KnowledgeArticle:
    community_id = await service.repository.get_article_community_id(article_id)
    if community_id is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Article not found"
        )
    current = await service.repository.get_article(
        article_id=article_id,
        user_id=user.id,
        include_unpublished=True,
    )
    if current is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Article not found"
        )
    if not has_permission(
        user,
        "content.write",
        ResourceScope(
            community_id=community_id,
            club_id=current.attribution.lead_club_id,
        ),
    ):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Forbidden")
    if not can_use_club_attribution(
        user,
        "content.write",
        community_id=community_id,
        lead_club_id=(
            payload.lead_club_id
            if "lead_club_id" in payload.model_fields_set
            else current.attribution.lead_club_id
        ),
        participating_club_ids=(
            payload.participating_club_ids
            if payload.participating_club_ids is not None
            else current.attribution.participating_club_ids
        ),
    ):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Forbidden")
    try:
        result = await service.update_article(article_id, payload, actor_id=user.id)
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error
    if result is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Article not found"
        )
    return result
