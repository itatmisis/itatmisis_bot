"""Public schema of analyst-only projections; never serialize a personal record here."""

from __future__ import annotations

from datetime import datetime
from typing import Generic, Literal, TypeVar

from pydantic import BaseModel

from community.feedback import FeedbackStatus, FeedbackType
from community.knowledge import (
    ArticleType,
    ContentStatus,
    KnowledgeArticle,
    KnowledgeArticleSummary,
)
from community.participation import ApplicationStatus
from community.privacy import PrivacyRequestStatus, PrivacyRequestType
from community.showcase import MentorAvailability, MentorshipRequestStatus


class Count(BaseModel):
    count: int


Bucket = TypeVar("Bucket", bound=Count)


class AnalystCounts(BaseModel, Generic[Bucket]):
    # A distinct envelope: a count is not a redacted individual or an empty list.
    groups: list[Bucket]


class FeedbackCount(Count):
    event_id: int | None
    feedback_type: FeedbackType
    status: FeedbackStatus


class MentorCount(Count):
    status: ContentStatus
    availability_status: MentorAvailability


class MentorshipCount(Count):
    status: MentorshipRequestStatus


class PlanCount(Count):
    occurrence_id: int


class ApplicationCount(Count):
    application_type: Literal["individual", "team"]
    status: ApplicationStatus


class TeamCount(Count):
    status: Literal["forming", "submitted", "approved", "rejected", "withdrawn"]


class PrivacyCount(Count):
    request_type: PrivacyRequestType
    status: PrivacyRequestStatus


class TargetCatalogEntry(BaseModel):
    id: int
    title: str


class TargetOccurrence(BaseModel):
    id: int
    starts_at: datetime


class TargetEvent(TargetCatalogEntry):
    occurrences: list[TargetOccurrence]


class AnalystBroadcastTargets(BaseModel):
    clubs: list[TargetCatalogEntry]
    events: list[TargetEvent]


class UnpublishedArticleAudit(BaseModel):
    """Check completeness of drafts without disclosing editorial text or private links."""

    id: int
    section_id: int
    article_type: ArticleType
    status: ContentStatus
    catalog_visible: bool
    has_title: bool
    has_summary: bool
    has_body: bool | None = None
    link_count: int | None = None

    @classmethod
    def from_article(cls, article: KnowledgeArticleSummary) -> UnpublishedArticleAudit:
        return cls(
            id=article.id,
            section_id=article.section_id,
            article_type=article.article_type,
            status=article.status,
            catalog_visible=article.catalog_visible,
            has_title=bool(article.title.strip()),
            has_summary=bool(article.summary.strip()),
            has_body=bool(article.body.strip())
            if isinstance(article, KnowledgeArticle)
            else None,
            link_count=len(article.links)
            if isinstance(article, KnowledgeArticle)
            else None,
        )
