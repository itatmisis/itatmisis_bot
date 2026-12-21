from __future__ import annotations

from datetime import datetime
from typing import Literal, Protocol
from urllib.parse import urlparse

from pydantic import BaseModel, Field, field_validator

from services.audit import AdminAuditService
from community.attribution import ActivityAttribution, ActivityOrigin, AttributionFields


ArticleType = Literal["club", "course", "opportunity", "about", "help"]
ContentStatus = Literal["draft", "published", "archived"]
LinkType = Literal["external", "chat", "internal", "showcase"]
SubscriptionTarget = Literal["club", "series", "article"]

# Authored copy is stored as TEXT; validate the full input rather than slicing it.
MAX_ARTICLE_SUMMARY_LENGTH = 2_000


class KnowledgeSection(BaseModel):
    id: int
    slug: str
    title: str
    description: str
    sort_order: int


class KnowledgeLink(BaseModel):
    id: int | None = None
    label: str = Field(min_length=1, max_length=128)
    url: str = Field(min_length=1, max_length=2048)
    link_type: LinkType = "external"
    sort_order: int = 0

    @field_validator("url")
    @classmethod
    def validate_url(cls, value: str) -> str:
        parsed = urlparse(value)
        if parsed.scheme == "https" and parsed.netloc:
            return value
        if parsed.scheme == "tg" and parsed.netloc:
            return value
        if value.startswith("/app/"):
            return value
        raise ValueError("link must be HTTPS, tg://, or an internal /app/ path")


class KnowledgeArticleSummary(BaseModel):
    id: int
    section_id: int
    section_slug: str
    slug: str
    article_type: ArticleType
    title: str
    summary: str
    updated_at: datetime | None = None
    cover_image_url: str | None = None
    catalog_visible: bool = True
    entity_type: str | None = None
    entity_id: int | None = None
    status: ContentStatus
    sort_order: int = 0
    subscribed: bool = False
    attribution: ActivityAttribution = Field(default_factory=ActivityAttribution)


class KnowledgeArticle(KnowledgeArticleSummary):
    body: str
    links: list[KnowledgeLink] = Field(default_factory=list)


class KnowledgeArticleCreate(AttributionFields):
    section_id: int = Field(gt=0)
    slug: str = Field(pattern=r"^[a-z0-9][a-z0-9-]{1,79}$")
    article_type: ArticleType
    title: str = Field(min_length=2, max_length=256)
    summary: str = Field(default="", max_length=MAX_ARTICLE_SUMMARY_LENGTH)
    body: str = Field(default="", max_length=50_000)
    cover_image_url: str | None = Field(default=None, max_length=2048)
    catalog_visible: bool = True
    entity_type: str | None = Field(default=None, max_length=64)
    entity_id: int | None = Field(default=None, gt=0)
    status: ContentStatus = "draft"
    sort_order: int = Field(default=0, ge=-10_000, le=10_000)
    links: list[KnowledgeLink] = Field(default_factory=list, max_length=30)

    @field_validator("cover_image_url")
    @classmethod
    def validate_cover_image_url(cls, value: str | None) -> str | None:
        if value is None:
            return None
        parsed = urlparse(value)
        if parsed.scheme == "https" and parsed.netloc:
            return value
        raise ValueError("cover image must use HTTPS")


class KnowledgeArticleUpdate(BaseModel):
    section_id: int | None = Field(default=None, gt=0)
    # Existing club articles use legacy underscore slugs (for example,
    # ``robot_club``). Keep accepting them on update so changing content or
    # links does not require a URL-breaking slug migration.
    slug: str | None = Field(default=None, pattern=r"^[a-z0-9][a-z0-9_-]{1,79}$")
    article_type: ArticleType | None = None
    title: str | None = Field(default=None, min_length=2, max_length=256)
    summary: str | None = Field(default=None, max_length=MAX_ARTICLE_SUMMARY_LENGTH)
    body: str | None = Field(default=None, max_length=50_000)
    cover_image_url: str | None = Field(default=None, max_length=2048)
    catalog_visible: bool | None = None
    status: ContentStatus | None = None
    sort_order: int | None = Field(default=None, ge=-10_000, le=10_000)
    links: list[KnowledgeLink] | None = Field(default=None, max_length=30)
    activity_origin: ActivityOrigin | None = None
    activity_type_id: int | None = Field(default=None, gt=0)
    semester_id: int | None = Field(default=None, gt=0)
    lead_club_id: int | None = Field(default=None, gt=0)
    participating_club_ids: list[int] | None = Field(default=None, max_length=30)
    partner_ids: list[int] | None = Field(default=None, max_length=30)

    @field_validator("cover_image_url")
    @classmethod
    def validate_cover_image_url(cls, value: str | None) -> str | None:
        if value is None:
            return None
        parsed = urlparse(value)
        if parsed.scheme == "https" and parsed.netloc:
            return value
        raise ValueError("cover image must use HTTPS")


class Subscription(BaseModel):
    target_type: SubscriptionTarget
    target_id: int
    notifications_enabled: bool


class KnowledgeRepository(Protocol):
    async def list_sections(
        self, *, community_id: int, include_empty: bool = False
    ) -> list[KnowledgeSection]:
        ...

    async def list_articles(
        self,
        *,
        user_id: int,
        community_id: int,
        section_slug: str | None,
        article_type: ArticleType | None,
        query: str | None,
        include_unpublished: bool = False,
    ) -> list[KnowledgeArticleSummary]:
        ...

    async def get_article(
        self,
        *,
        article_id: int,
        user_id: int,
        include_unpublished: bool = False,
    ) -> KnowledgeArticle | None:
        ...

    async def get_article_by_slug(
        self,
        *,
        article_slug: str,
        user_id: int,
        community_id: int,
        include_unpublished: bool = False,
    ) -> KnowledgeArticle | None:
        ...

    async def create_article(
        self, payload: KnowledgeArticleCreate, *, actor_id: int
    ) -> int:
        ...

    async def update_article(
        self,
        article_id: int,
        payload: KnowledgeArticleUpdate,
        *,
        actor_id: int,
    ) -> bool:
        ...

    async def get_article_community_id(self, article_id: int) -> int | None:
        ...

    async def get_section_community_id(self, section_id: int) -> int | None:
        ...

    async def set_subscription(
        self,
        *,
        user_id: int,
        target_type: SubscriptionTarget,
        target_id: int,
        subscribed: bool,
    ) -> bool:
        ...

    async def list_subscriptions(self, *, user_id: int) -> list[Subscription]:
        ...


class KnowledgeService:
    def __init__(
        self, repository: KnowledgeRepository, audit: AdminAuditService
    ) -> None:
        self.repository = repository
        self.audit = audit

    async def create_article(
        self,
        payload: KnowledgeArticleCreate,
        *,
        actor_id: int,
    ) -> KnowledgeArticle:
        if payload.status == "published" and payload.article_type not in {"about", "help"}:
            payload.validate_for_publication()
        article_id = await self.repository.create_article(payload, actor_id=actor_id)
        await self.audit.record(
            actor_id=actor_id,
            action="knowledge.article_created",
            entity_type="knowledge_article",
            entity_id=str(article_id),
            details={"section_id": payload.section_id, "status": payload.status},
        )
        article = await self.repository.get_article(
            article_id=article_id,
            user_id=actor_id,
            include_unpublished=True,
        )
        if article is None:
            raise RuntimeError("created knowledge article could not be loaded")
        return article

    async def update_article(
        self,
        article_id: int,
        payload: KnowledgeArticleUpdate,
        *,
        actor_id: int,
    ) -> KnowledgeArticle | None:
        if not payload.model_fields_set:
            raise ValueError("at least one field must be provided")
        current = await self.repository.get_article(
            article_id=article_id,
            user_id=actor_id,
            include_unpublished=True,
        )
        if current is None:
            return None
        relation = current.attribution
        attribution = AttributionFields(
            activity_origin=payload.activity_origin or relation.activity_origin,
            activity_type_id=(payload.activity_type_id if "activity_type_id" in payload.model_fields_set else relation.activity_type_id),
            semester_id=(payload.semester_id if "semester_id" in payload.model_fields_set else relation.semester_id),
            lead_club_id=(payload.lead_club_id if "lead_club_id" in payload.model_fields_set else relation.lead_club_id),
            participating_club_ids=(payload.participating_club_ids if payload.participating_club_ids is not None else relation.participating_club_ids),
            partner_ids=(payload.partner_ids if payload.partner_ids is not None else relation.partner_ids),
        )
        if (
            (payload.status or current.status) == "published"
            and (payload.article_type or current.article_type) not in {"about", "help"}
        ):
            attribution.validate_for_publication()
        if not await self.repository.update_article(
            article_id,
            payload,
            actor_id=actor_id,
        ):
            return None
        await self.audit.record(
            actor_id=actor_id,
            action="knowledge.article_updated",
            entity_type="knowledge_article",
            entity_id=str(article_id),
            details={"fields": sorted(payload.model_fields_set)},
        )
        return await self.repository.get_article(
            article_id=article_id,
            user_id=actor_id,
            include_unpublished=True,
        )
