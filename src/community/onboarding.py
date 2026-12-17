from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field, field_validator, model_validator


OnboardingStatus = Literal["draft", "active", "finished", "archived"]


OnboardingTaskId = Literal["profile", "club_subscription", "article_views", "event_plans", "stand_checkins"]


class OnboardingTaskProgress(BaseModel):
    id: OnboardingTaskId
    title: str
    current: int
    required: int
    completed: bool


class OnboardingStand(BaseModel):
    club_id: int
    club_title: str
    club_logo_url: str | None = None
    event_id: int
    event_title: str
    event_status: str
    occurrence_id: int | None = None
    checked_in_at: datetime | None = None


class OnboardingProgress(BaseModel):
    challenge_id: int
    slug: str
    title: str
    description: str
    reward_title: str
    starts_at: datetime
    ends_at: datetime
    status: OnboardingStatus
    enrolled_at: datetime
    completed_at: datetime | None = None
    reward_issued_at: datetime | None = None
    tasks: list[OnboardingTaskProgress]
    stands: list[OnboardingStand] = Field(default_factory=list)
    completed_tasks: int
    total_tasks: int
    completed: bool


class OnboardingParticipant(BaseModel):
    user_id: int
    display_name: str
    username: str | None = None
    educational_group: str | None = None
    enrolled_at: datetime
    completed_at: datetime | None = None
    reward_issued_at: datetime | None = None
    completed_tasks: int
    total_tasks: int
    profile_completed: bool
    club_subscriptions: int
    article_views: int
    event_plans: int
    stand_checkins: int


class OnboardingAdminDashboard(BaseModel):
    challenge_id: int
    campaign_id: int | None = None
    slug: str
    title: str
    description: str
    reward_title: str
    starts_at: datetime
    ends_at: datetime
    status: OnboardingStatus
    require_profile_completed: bool
    required_club_subscriptions: int
    required_article_views: int
    required_event_plans: int
    required_stand_checkins: int
    enrolled_count: int
    completed_count: int
    awaiting_reward_count: int
    reward_issued_count: int
    participants: list[OnboardingParticipant] = Field(default_factory=list)
    stands: list[OnboardingStand] = Field(default_factory=list)


class OnboardingChallengeUpdate(BaseModel):
    title: str | None = Field(default=None, min_length=2, max_length=256)
    description: str | None = Field(default=None, max_length=1000)
    reward_title: str | None = Field(default=None, max_length=256)
    starts_at: datetime | None = None
    ends_at: datetime | None = None
    status: OnboardingStatus | None = None
    require_profile_completed: bool | None = None
    required_club_subscriptions: int | None = Field(default=None, ge=0, le=20)
    required_article_views: int | None = Field(default=None, ge=0, le=20)
    required_event_plans: int | None = Field(default=None, ge=0, le=20)
    required_stand_checkins: int | None = Field(default=None, ge=0, le=20)

    @field_validator("starts_at", "ends_at")
    @classmethod
    def datetimes_have_timezone(cls, value: datetime | None) -> datetime | None:
        if value is not None and (value.tzinfo is None or value.utcoffset() is None):
            raise ValueError("datetime must include a timezone")
        return value

    @model_validator(mode="after")
    def interval_is_valid_when_complete(self) -> "OnboardingChallengeUpdate":
        if self.starts_at and self.ends_at and self.ends_at <= self.starts_at:
            raise ValueError("ends_at must be later than starts_at")
        return self


class PrepareOnboardingStands(BaseModel):
    starts_at: datetime
    ends_at: datetime
    place_name: str = Field(min_length=2, max_length=256)
    place_details: str = Field(default="", max_length=1000)

    @field_validator("starts_at", "ends_at")
    @classmethod
    def stand_datetimes_have_timezone(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("datetime must include a timezone")
        return value

    @model_validator(mode="after")
    def stand_interval_is_valid(self) -> "PrepareOnboardingStands":
        if self.ends_at <= self.starts_at:
            raise ValueError("ends_at must be later than starts_at")
        return self


class PreparedOnboardingStands(BaseModel):
    created_event_ids: list[int] = Field(default_factory=list)
    existing_event_ids: list[int] = Field(default_factory=list)
    stands: list[OnboardingStand] = Field(default_factory=list)
