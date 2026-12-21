from __future__ import annotations

from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status

from community.attribution import ActivityAttribution, AttributionCatalog
from community.analytics import UsageAnalyticsDashboard
from community.attendance import UserLookup
from community.knowledge import (
    KnowledgeArticle,
    KnowledgeArticleCreate,
    KnowledgeArticleSummary,
    KnowledgeArticleUpdate,
    KnowledgeSection,
    KnowledgeService,
)
from community.showcase import (
    AdminMentor,
    AdminMentorSummary,
    AdminMentorshipRequest,
    MentorCreate,
    MentorUpdate,
    MentorshipProgramSettings,
    MentorshipProgramSettingsUpdate,
    MentorshipRequestUpdate,
    ShowcaseService,
)
from web.dependencies import (
    CmsAnalyticsActorId,
    CmsContentActorId,
    CmsMentorActorId,
    CmsMentorshipActorId,
    get_analytics_repository,
    get_attribution_repository,
    get_knowledge_service,
    get_showcase_service,
)
from repositories.community.attribution import PostgresAttributionRepository
from repositories.community.analytics import PostgresAnalyticsRepository
from web.mentorship_exports import build_mentorship_export


router = APIRouter(prefix="/api/v1/cms", tags=["cms-service"])


@router.get("/analytics/usage", response_model=UsageAnalyticsDashboard)
async def usage_analytics(
    actor_id: CmsAnalyticsActorId,
    repository: Annotated[
        PostgresAnalyticsRepository, Depends(get_analytics_repository)
    ],
    days: int = Query(default=30, ge=7, le=365),
    surface: Literal["bot", "mini_app"] | None = None,
) -> UsageAnalyticsDashboard:
    del actor_id
    return await repository.usage_dashboard(
        community_id=1,
        days=days,
        surface=surface,
    )


def _activity_type_slug(article_type: str, article_slug: str) -> str:
    special_types = {
        "programma-mentorstva": "mentorship",
        "podderzhka-na-sorevnovaniyah": "participation-support",
        "vyezdnye-poezdki": "trip",
        "meropriyatiya": "event",
        "podbor-komandy": "team-recruitment",
        "obrazovanie": "course",
    }
    if article_slug in special_types:
        return special_types[article_slug]
    if article_type == "course":
        return "course"
    return "educational-material"


def _ensure_cms_attribution(
    payload: KnowledgeArticleCreate | KnowledgeArticleUpdate,
    *,
    article_type: str,
    article_slug: str,
    current: ActivityAttribution | None,
    catalog: AttributionCatalog,
) -> None:
    """Fill safe ITAM defaults when CMS publishes native owned content."""
    current = current or ActivityAttribution()
    if getattr(payload, "activity_origin", None) in {None, "unknown"}:
        if current.activity_origin == "unknown":
            payload.activity_origin = "own"

    if getattr(payload, "activity_type_id", None) is None and current.activity_type_id is None:
        desired_slug = _activity_type_slug(article_type, article_slug)
        activity_type = next(
            (item for item in catalog.activity_types if item.slug == desired_slug),
            None,
        )
        if activity_type is None:
            raise ValueError(f"activity type {desired_slug!r} is not configured")
        payload.activity_type_id = activity_type.id

    if getattr(payload, "semester_id", None) is None and current.semester_id is None:
        semester = next(
            (item for item in catalog.semesters if item.status == "active"),
            catalog.semesters[0] if catalog.semesters else None,
        )
        if semester is None:
            raise ValueError("active semester is not configured")
        payload.semester_id = semester.id

    if getattr(payload, "lead_club_id", None) is None and current.lead_club_id is None:
        unit = next((item for item in catalog.units if item.slug == "itam"), None)
        if unit is None:
            raise ValueError("ITAM platform unit is not configured")
        payload.lead_club_id = unit.id


@router.get("/knowledge/sections", response_model=list[KnowledgeSection])
async def list_sections(
    actor_id: CmsContentActorId,
    service: Annotated[KnowledgeService, Depends(get_knowledge_service)],
) -> list[KnowledgeSection]:
    del actor_id
    return await service.repository.list_sections(community_id=1, include_empty=True)


@router.get("/knowledge/articles", response_model=list[KnowledgeArticleSummary])
async def list_articles(
    actor_id: CmsContentActorId,
    service: Annotated[KnowledgeService, Depends(get_knowledge_service)],
) -> list[KnowledgeArticleSummary]:
    return await service.repository.list_articles(
        user_id=actor_id,
        community_id=1,
        section_slug=None,
        article_type=None,
        query=None,
        include_unpublished=True,
    )


@router.get("/knowledge/articles/{article_id}", response_model=KnowledgeArticle)
async def get_article(
    article_id: int,
    actor_id: CmsContentActorId,
    service: Annotated[KnowledgeService, Depends(get_knowledge_service)],
) -> KnowledgeArticle:
    article = await service.repository.get_article(
        article_id=article_id,
        user_id=actor_id,
        include_unpublished=True,
    )
    if article is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Article not found")
    return article


@router.post(
    "/knowledge/articles",
    response_model=KnowledgeArticle,
    status_code=status.HTTP_201_CREATED,
)
async def create_article(
    payload: KnowledgeArticleCreate,
    actor_id: CmsContentActorId,
    service: Annotated[KnowledgeService, Depends(get_knowledge_service)],
    attribution_repository: Annotated[
        PostgresAttributionRepository, Depends(get_attribution_repository)
    ],
) -> KnowledgeArticle:
    try:
        if payload.status == "published" and payload.article_type not in {"about", "help"}:
            _ensure_cms_attribution(
                payload,
                article_type=payload.article_type,
                article_slug=payload.slug,
                current=None,
                catalog=await attribution_repository.catalog(community_id=1),
            )
        return await service.create_article(payload, actor_id=actor_id)
    except ValueError as error:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(error)) from error


@router.patch("/knowledge/articles/{article_id}", response_model=KnowledgeArticle)
async def update_article(
    article_id: int,
    payload: KnowledgeArticleUpdate,
    actor_id: CmsContentActorId,
    service: Annotated[KnowledgeService, Depends(get_knowledge_service)],
    attribution_repository: Annotated[
        PostgresAttributionRepository, Depends(get_attribution_repository)
    ],
) -> KnowledgeArticle:
    try:
        current = await service.repository.get_article(
            article_id=article_id,
            user_id=actor_id,
            include_unpublished=True,
        )
        if current is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Article not found",
            )
        target_status = payload.status or current.status
        target_type = payload.article_type or current.article_type
        if target_status == "published" and target_type not in {"about", "help"}:
            _ensure_cms_attribution(
                payload,
                article_type=target_type,
                article_slug=payload.slug or current.slug,
                current=current.attribution,
                catalog=await attribution_repository.catalog(community_id=1),
            )
        article = await service.update_article(article_id, payload, actor_id=actor_id)
    except ValueError as error:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(error)) from error
    if article is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Article not found")
    return article


@router.get("/mentors", response_model=list[AdminMentorSummary])
async def list_mentors(
    actor_id: CmsMentorActorId,
    service: Annotated[ShowcaseService, Depends(get_showcase_service)],
) -> list[AdminMentorSummary]:
    del actor_id
    return await service.repository.list_admin_mentors(community_id=1)


@router.get("/mentors/users", response_model=list[UserLookup])
async def search_mentor_users(
    actor_id: CmsMentorActorId,
    service: Annotated[ShowcaseService, Depends(get_showcase_service)],
    query: str = Query(default="", max_length=128),
) -> list[UserLookup]:
    del actor_id
    return await service.repository.search_users(query, limit=20)


@router.get("/mentors/export.csv", response_class=Response)
async def export_mentors(
    actor_id: CmsMentorActorId,
    service: Annotated[ShowcaseService, Depends(get_showcase_service)],
) -> Response:
    del actor_id
    return await build_mentorship_export("mentors", service.repository)


@router.get("/mentors/{mentor_id}", response_model=AdminMentor)
async def get_mentor(
    mentor_id: int,
    actor_id: CmsMentorActorId,
    service: Annotated[ShowcaseService, Depends(get_showcase_service)],
) -> AdminMentor:
    del actor_id
    mentor = await service.repository.get_admin_mentor(mentor_id=mentor_id)
    if mentor is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Mentor not found")
    return mentor


@router.post("/mentors", response_model=AdminMentor, status_code=status.HTTP_201_CREATED)
async def create_mentor(
    payload: MentorCreate,
    actor_id: CmsMentorActorId,
    service: Annotated[ShowcaseService, Depends(get_showcase_service)],
) -> AdminMentor:
    try:
        return await service.create_mentor(payload, actor_id=actor_id)
    except ValueError as error:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(error)) from error


@router.patch("/mentors/{mentor_id}", response_model=AdminMentor)
async def update_mentor(
    mentor_id: int,
    payload: MentorUpdate,
    actor_id: CmsMentorActorId,
    service: Annotated[ShowcaseService, Depends(get_showcase_service)],
) -> AdminMentor:
    try:
        mentor = await service.update_mentor(mentor_id, payload, actor_id=actor_id)
    except ValueError as error:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(error)) from error
    if mentor is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Mentor not found")
    return mentor


@router.get("/mentorship/requests", response_model=list[AdminMentorshipRequest])
async def list_requests(
    actor_id: CmsMentorshipActorId,
    service: Annotated[ShowcaseService, Depends(get_showcase_service)],
    request_status: Annotated[str | None, Query(alias="status", max_length=32)] = None,
) -> list[AdminMentorshipRequest]:
    del actor_id
    return await service.repository.list_requests(status=request_status)


@router.get("/mentorship/requests/export.csv", response_class=Response)
async def export_requests(
    actor_id: CmsMentorshipActorId,
    service: Annotated[ShowcaseService, Depends(get_showcase_service)],
) -> Response:
    del actor_id
    return await build_mentorship_export("requests", service.repository)


@router.patch("/mentorship/requests/{request_id}", response_model=AdminMentorshipRequest)
async def update_request(
    request_id: int,
    payload: MentorshipRequestUpdate,
    actor_id: CmsMentorshipActorId,
    service: Annotated[ShowcaseService, Depends(get_showcase_service)],
) -> AdminMentorshipRequest:
    try:
        request = await service.update_request(request_id, payload, actor_id=actor_id)
    except ValueError as error:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(error)) from error
    if request is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Request not found")
    return request


@router.get("/mentorship/settings", response_model=MentorshipProgramSettings)
async def get_mentorship_settings(
    actor_id: CmsMentorshipActorId,
    service: Annotated[ShowcaseService, Depends(get_showcase_service)],
) -> MentorshipProgramSettings:
    del actor_id
    return await service.repository.get_program_settings(community_id=1)


@router.put("/mentorship/settings", response_model=MentorshipProgramSettings)
async def update_mentorship_settings(
    payload: MentorshipProgramSettingsUpdate,
    actor_id: CmsMentorshipActorId,
    service: Annotated[ShowcaseService, Depends(get_showcase_service)],
) -> MentorshipProgramSettings:
    settings = await service.repository.update_program_settings(
        payload,
        community_id=1,
        actor_id=actor_id,
    )
    await service.audit.record(
        actor_id=actor_id,
        action="mentorship.settings_updated",
        entity_type="community",
        entity_id="1",
        details=payload.model_dump(),
    )
    return settings
