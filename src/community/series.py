from __future__ import annotations

from typing import Annotated, Literal, Protocol

from pydantic import BaseModel, Field, StringConstraints, field_validator

from services.audit import AdminAuditService
from community.attribution import ActivityAttribution, ActivityOrigin, AttributionFields


SeriesType = Literal["course", "club", "program"]
SeriesTitle = Annotated[str, StringConstraints(strip_whitespace=True, min_length=2, max_length=256)]
SeriesStatus = Literal["draft", "published", "archived"]


class SeriesCreate(AttributionFields):
    community_id: int = Field(gt=0)
    slug: str = Field(pattern=r"^[a-z0-9][a-z0-9-]{1,79}$")
    title: SeriesTitle
    summary: str = Field(default="", max_length=500)
    description: str = Field(default="", max_length=20_000)
    series_type: SeriesType = "course"
    teacher_user_id: int | None = Field(default=None, gt=0)
    chat_url: str | None = Field(default=None, max_length=2048)
    status: SeriesStatus = "draft"


class SeriesUpdate(BaseModel):
    title: SeriesTitle | None = None
    series_type: SeriesType | None = None
    summary: str | None = Field(default=None, max_length=500)
    description: str | None = Field(default=None, max_length=20_000)
    teacher_user_id: int | None = Field(default=None, gt=0)
    chat_url: str | None = Field(default=None, max_length=2048)
    status: SeriesStatus | None = None
    activity_origin: ActivityOrigin | None = None
    activity_type_id: int | None = Field(default=None, gt=0)
    semester_id: int | None = Field(default=None, gt=0)
    lead_club_id: int | None = Field(default=None, gt=0)
    participating_club_ids: list[int] | None = Field(default=None, max_length=30)
    partner_ids: list[int] | None = Field(default=None, max_length=30)

    @field_validator("title", "series_type")
    @classmethod
    def reject_null_metadata(cls, value: str | None) -> str:
        if value is None:
            raise ValueError("series metadata cannot be null; omit it to keep the current value")
        return value


class SeriesView(BaseModel):
    id: int
    community_id: int
    slug: str
    title: str
    summary: str
    description: str
    series_type: SeriesType
    status: SeriesStatus
    teacher_user_id: int | None = None
    teacher_name: str | None = None
    chat_url: str | None = None
    subscribed: bool = False
    upcoming_occurrences: int = 0
    attribution: ActivityAttribution = Field(default_factory=ActivityAttribution)


class SeriesPublicationResult(BaseModel):
    series: SeriesView
    published_event_ids: list[int] = Field(default_factory=list)
    published_article_ids: list[int] = Field(default_factory=list)


class SeriesRepository(Protocol):
    async def list_series(
        self,
        *,
        user_id: int,
        community_id: int,
        series_type: SeriesType | None,
        include_unpublished: bool = False,
    ) -> list[SeriesView]:
        ...

    async def get_series(
        self,
        *,
        series_id: int,
        user_id: int,
        include_unpublished: bool = False,
    ) -> SeriesView | None:
        ...

    async def create_series(self, payload: SeriesCreate) -> int:
        ...

    async def update_series(self, series_id: int, payload: SeriesUpdate) -> bool:
        ...

    async def get_series_community_id(self, series_id: int) -> int | None:
        ...

    async def publish_program(self, series_id: int) -> tuple[list[int], list[int]]:
        ...


class SeriesService:
    def __init__(self, repository: SeriesRepository, audit: AdminAuditService) -> None:
        self.repository = repository
        self.audit = audit

    async def create(
        self,
        payload: SeriesCreate,
        *,
        actor_id: int,
    ) -> SeriesView:
        if payload.status == "published":
            payload.validate_for_publication()
        series_id = await self.repository.create_series(payload)
        await self.audit.record(
            actor_id=actor_id,
            action="series.created",
            entity_type="event_series",
            entity_id=str(series_id),
            details={"community_id": payload.community_id, "type": payload.series_type},
        )
        result = await self.repository.get_series(
            series_id=series_id,
            user_id=actor_id,
            include_unpublished=True,
        )
        if result is None:
            raise RuntimeError("created series could not be loaded")
        return result

    async def update(
        self,
        series_id: int,
        payload: SeriesUpdate,
        *,
        actor_id: int,
    ) -> SeriesView | None:
        if not payload.model_fields_set:
            raise ValueError("at least one field must be provided")
        current = await self.repository.get_series(
            series_id=series_id,
            user_id=actor_id,
            include_unpublished=True,
        )
        if current is None:
            return None
        if payload.title is None and not current.title.strip():
            raise ValueError("provide a title when editing a series with missing metadata")
        relation = current.attribution
        attribution = AttributionFields(
            activity_origin=payload.activity_origin or relation.activity_origin,
            activity_type_id=(
                payload.activity_type_id
                if "activity_type_id" in payload.model_fields_set
                else relation.activity_type_id
            ),
            semester_id=(
                payload.semester_id
                if "semester_id" in payload.model_fields_set
                else relation.semester_id
            ),
            lead_club_id=(
                payload.lead_club_id
                if "lead_club_id" in payload.model_fields_set
                else relation.lead_club_id
            ),
            participating_club_ids=(
                payload.participating_club_ids
                if payload.participating_club_ids is not None
                else relation.participating_club_ids
            ),
            partner_ids=(
                payload.partner_ids
                if payload.partner_ids is not None
                else relation.partner_ids
            ),
        )
        if (payload.status or current.status) == "published":
            attribution.validate_for_publication()
        if not await self.repository.update_series(series_id, payload):
            return None
        await self.audit.record(
            actor_id=actor_id,
            action="series.updated",
            entity_type="event_series",
            entity_id=str(series_id),
            details={"fields": sorted(payload.model_fields_set)},
        )
        return await self.repository.get_series(
            series_id=series_id,
            user_id=actor_id,
            include_unpublished=True,
        )

    async def publish_program(
        self,
        series_id: int,
        *,
        actor_id: int,
    ) -> SeriesPublicationResult | None:
        current = await self.repository.get_series(
            series_id=series_id,
            user_id=actor_id,
            include_unpublished=True,
        )
        if current is None:
            return None
        event_ids, article_ids = await self.repository.publish_program(series_id)
        result = await self.repository.get_series(
            series_id=series_id,
            user_id=actor_id,
            include_unpublished=True,
        )
        if result is None:
            raise RuntimeError("published series could not be loaded")
        await self.audit.record(
            actor_id=actor_id,
            action="series.program_published",
            entity_type="event_series",
            entity_id=str(series_id),
            details={"event_ids": event_ids, "article_ids": article_ids},
        )
        return SeriesPublicationResult(
            series=result,
            published_event_ids=event_ids,
            published_article_ids=article_ids,
        )
