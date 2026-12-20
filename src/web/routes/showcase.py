from __future__ import annotations

import base64
import json
import re
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response, status
from pydantic import BaseModel

from bot.settings import Settings

from community.auth import WebAuthService
from community.knowledge import KnowledgeArticle, KnowledgeArticleSummary, KnowledgeService
from community.showcase import (
    Mentor,
    MentorSummary,
    MentorshipRequest,
    MentorshipRequestCreate,
    ShowcaseService,
)
from web.dependencies import (
    CurrentUser,
    get_auth_service,
    get_knowledge_service,
    get_settings,
    get_showcase_service,
)

from web.mentorship_exports import export_key, require_export_access


router = APIRouter(prefix="/api/v1", tags=["showcase"])


class PublicShowcase(BaseModel):
    opportunities: list[KnowledgeArticleSummary]
    mentors: list[MentorSummary]


@router.get("/public/mentorship-exports/{token}", response_class=Response)
@router.head("/public/mentorship-exports/{token}", response_class=Response, include_in_schema=False)
async def download_mentorship_export(
    token: str,
    request: Request,
    auth_service: Annotated[WebAuthService, Depends(get_auth_service)],
) -> Response:
    if not re.fullmatch(r"[A-Za-z0-9_-]{43}", token):
        raise HTTPException(status_code=404, detail="Файл не найден")
    cached = await request.app.state.redis.get(export_key(token))
    if cached is None:
        raise HTTPException(status_code=410, detail="Срок ссылки истек. Скачайте CSV еще раз")
    document = json.loads(cached)
    user = await auth_service.resolve_user(document["user_id"])
    if user is None or not user.personal_data_consent.accepted:
        raise HTTPException(status_code=403, detail="Нет доступа к файлу")
    require_export_access(user, document["kind"])
    return Response(content=base64.b64decode(document["content"]), headers=document["headers"])


@router.get("/public/showcase", response_model=PublicShowcase)
async def public_showcase(
    knowledge: Annotated[KnowledgeService, Depends(get_knowledge_service)],
    showcase: Annotated[ShowcaseService, Depends(get_showcase_service)],
) -> PublicShowcase:
    opportunities = await knowledge.repository.list_articles(
        user_id=0,
        community_id=1,
        section_slug="opportunities",
        article_type=None,
        query=None,
    )
    mentors = await showcase.repository.list_mentors(community_id=1)
    return PublicShowcase(opportunities=opportunities, mentors=mentors)


@router.get("/public/mentors/{mentor_slug}", response_model=Mentor)
async def public_mentor(
    mentor_slug: str,
    service: Annotated[ShowcaseService, Depends(get_showcase_service)],
) -> Mentor:
    mentor = await service.repository.get_mentor(slug=mentor_slug)
    if mentor is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Mentor not found")
    return mentor


@router.get("/public/showcase/pages/{page_slug}", response_model=KnowledgeArticle)
async def public_showcase_page(
    page_slug: str,
    knowledge: Annotated[KnowledgeService, Depends(get_knowledge_service)],
) -> KnowledgeArticle:
    article = await knowledge.repository.get_article_by_slug(
        article_slug=page_slug,
        user_id=0,
        community_id=1,
    )
    if article is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Page not found")
    return article


@router.get("/mentors", response_model=list[MentorSummary])
async def list_mentors(
    user: CurrentUser,
    service: Annotated[ShowcaseService, Depends(get_showcase_service)],
    query: Annotated[str | None, Query(max_length=120)] = None,
    specialty: Annotated[str | None, Query(max_length=120)] = None,
) -> list[MentorSummary]:
    del user
    return await service.repository.list_mentors(
        community_id=1, query=query, specialty=specialty
    )


@router.get("/mentors/{mentor_id}", response_model=Mentor)
async def get_mentor(
    mentor_id: int,
    user: CurrentUser,
    service: Annotated[ShowcaseService, Depends(get_showcase_service)],
) -> Mentor:
    del user
    mentor = await service.repository.get_mentor(mentor_id=mentor_id)
    if mentor is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Mentor not found")
    return mentor


@router.post(
    "/mentorship/requests",
    response_model=MentorshipRequest,
    status_code=status.HTTP_201_CREATED,
)
async def submit_request(
    payload: MentorshipRequestCreate,
    user: CurrentUser,
    service: Annotated[ShowcaseService, Depends(get_showcase_service)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> MentorshipRequest:
    try:
        return await service.repository.submit_request(
            payload,
            user_id=user.id,
            track_analytics=settings.feature_analytics_enabled,
        )
    except ValueError as error:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(error)) from error


@router.get("/me/mentorship/requests", response_model=list[MentorshipRequest])
async def my_requests(
    user: CurrentUser,
    service: Annotated[ShowcaseService, Depends(get_showcase_service)],
) -> list[MentorshipRequest]:
    return [
        MentorshipRequest.model_validate(item.model_dump())
        for item in await service.repository.list_requests(user_id=user.id)
    ]


@router.delete(
    "/me/mentorship/requests/{request_id}", status_code=status.HTTP_204_NO_CONTENT
)
async def withdraw_request(
    request_id: int,
    user: CurrentUser,
    service: Annotated[ShowcaseService, Depends(get_showcase_service)],
) -> None:
    if not await service.repository.withdraw_request(request_id, user_id=user.id):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Request cannot be withdrawn",
        )
