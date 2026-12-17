from __future__ import annotations

from datetime import datetime
from typing import Literal, Protocol

from pydantic import BaseModel, Field, field_validator, model_validator

from services.audit import AdminAuditService


CampaignStatus = Literal["draft", "published", "active", "finished", "archived"]


def _timezone_required(value: datetime) -> datetime:
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError("datetime must include a timezone")
    return value


class CampaignCreate(BaseModel):
    community_id: int = Field(gt=0)
    slug: str = Field(pattern=r"^[a-z0-9][a-z0-9-]{1,79}$")
    title: str = Field(min_length=2, max_length=256)
    description: str = Field(default="", max_length=20_000)
    starts_at: datetime
    ends_at: datetime
    status: CampaignStatus = "draft"
    leaderboard_enabled: bool = False

    _starts_timezone = field_validator("starts_at")(_timezone_required)
    _ends_timezone = field_validator("ends_at")(_timezone_required)

    @model_validator(mode="after")
    def validate_interval(self) -> "CampaignCreate":
        if self.ends_at <= self.starts_at:
            raise ValueError("ends_at must be later than starts_at")
        return self


class CampaignUpdate(BaseModel):
    title: str | None = Field(default=None, min_length=2, max_length=256)
    description: str | None = Field(default=None, max_length=20_000)
    starts_at: datetime | None = None
    ends_at: datetime | None = None
    status: CampaignStatus | None = None
    leaderboard_enabled: bool | None = None


class CampaignView(BaseModel):
    id: int
    community_id: int
    slug: str
    title: str
    description: str
    starts_at: datetime
    ends_at: datetime
    status: CampaignStatus
    leaderboard_enabled: bool


class CampaignPublicationResult(BaseModel):
    campaign: CampaignView
    published_event_ids: list[int] = Field(default_factory=list)


class CampaignRepository(Protocol):
    async def list_campaigns(
        self, *, community_id: int, include_unpublished: bool
    ) -> list[CampaignView]:
        ...

    async def get_campaign(self, campaign_id: int) -> CampaignView | None:
        ...

    async def create_campaign(self, payload: CampaignCreate) -> int:
        ...

    async def update_campaign(self, campaign_id: int, payload: CampaignUpdate) -> bool:
        ...

    async def publish_program(self, campaign_id: int) -> list[int]:
        ...


class CampaignService:
    def __init__(
        self, repository: CampaignRepository, audit: AdminAuditService
    ) -> None:
        self.repository = repository
        self.audit = audit

    async def create(self, payload: CampaignCreate, *, actor_id: int) -> CampaignView:
        campaign_id = await self.repository.create_campaign(payload)
        await self.audit.record(
            actor_id=actor_id,
            action="campaign.created",
            entity_type="campaign",
            entity_id=str(campaign_id),
            details={"community_id": payload.community_id},
        )
        result = await self.repository.get_campaign(campaign_id)
        if result is None:
            raise RuntimeError("created campaign could not be loaded")
        return result

    async def update(
        self,
        campaign_id: int,
        payload: CampaignUpdate,
        *,
        actor_id: int,
    ) -> CampaignView | None:
        if not payload.model_fields_set:
            raise ValueError("at least one field must be provided")
        current = await self.repository.get_campaign(campaign_id)
        if current is None:
            return None
        starts_at = payload.starts_at or current.starts_at
        ends_at = payload.ends_at or current.ends_at
        _timezone_required(starts_at)
        _timezone_required(ends_at)
        if ends_at <= starts_at:
            raise ValueError("ends_at must be later than starts_at")
        await self.repository.update_campaign(campaign_id, payload)
        await self.audit.record(
            actor_id=actor_id,
            action="campaign.updated",
            entity_type="campaign",
            entity_id=str(campaign_id),
            details={"fields": sorted(payload.model_fields_set)},
        )
        return await self.repository.get_campaign(campaign_id)

    async def publish_program(
        self,
        campaign_id: int,
        *,
        actor_id: int,
    ) -> CampaignPublicationResult | None:
        current = await self.repository.get_campaign(campaign_id)
        if current is None:
            return None
        published_event_ids = await self.repository.publish_program(campaign_id)
        campaign = await self.repository.get_campaign(campaign_id)
        if campaign is None:
            raise RuntimeError("published campaign could not be loaded")
        await self.audit.record(
            actor_id=actor_id,
            action="campaign.program_published",
            entity_type="campaign",
            entity_id=str(campaign_id),
            details={"event_ids": published_event_ids},
        )
        return CampaignPublicationResult(
            campaign=campaign,
            published_event_ids=published_event_ids,
        )
