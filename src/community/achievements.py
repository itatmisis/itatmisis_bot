from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator, model_validator


class AchievementLevel(BaseModel):
    level: int = Field(ge=1, le=100)
    label: str = Field(default="", max_length=100)
    image_url: str | None = Field(default=None, max_length=2048)


def validate_achievement_levels(
    levels: list[AchievementLevel] | None,
) -> list[AchievementLevel] | None:
    if not levels:
        return levels
    ordered = sorted(levels, key=lambda item: item.level)
    expected = list(range(1, len(ordered) + 1))
    actual = [item.level for item in ordered]
    if actual != expected:
        raise ValueError("Achievement levels must be consecutive and start at 1")
    return ordered


def next_achievement_level(current_level: int | None, levels: list[int]) -> int:
    ordered = sorted(set(levels))
    if not ordered or ordered[0] != 1:
        raise ValueError("Achievement must have a first level")
    if current_level is None:
        return 1
    for level in ordered:
        if level > current_level:
            return level
    raise ValueError("Achievement is already at the maximum level")


class AchievementCreate(BaseModel):
    community_id: int = Field(gt=0)
    slug: str = Field(pattern=r"^[a-z0-9][a-z0-9-]{1,79}$")
    title: str = Field(min_length=2, max_length=256)
    description: str = Field(default="", max_length=2000)
    image_url: str | None = Field(default=None, max_length=2048)
    visibility: Literal["public", "private"] = "public"
    award_mode: Literal["manual", "automatic"] = "manual"
    rule: dict[str, Any] = Field(default_factory=dict)
    status: Literal["draft", "published", "archived"] = "draft"
    has_levels: bool = True
    levels: list[AchievementLevel] = Field(default_factory=list, max_length=100)

    @field_validator("levels")
    @classmethod
    def levels_are_consecutive(
        cls, value: list[AchievementLevel]
    ) -> list[AchievementLevel]:
        return validate_achievement_levels(value) or []

    @model_validator(mode="after")
    def levels_match_mode(self) -> "AchievementCreate":
        if not self.has_levels and self.levels:
            raise ValueError("Achievement without levels cannot contain levels")
        return self


class AchievementUpdate(BaseModel):
    title: str | None = Field(default=None, min_length=2, max_length=256)
    description: str | None = Field(default=None, max_length=2000)
    image_url: str | None = Field(default=None, max_length=2048)
    visibility: Literal["public", "private"] | None = None
    award_mode: Literal["manual", "automatic"] | None = None
    rule: dict[str, Any] | None = None
    status: Literal["draft", "published", "archived"] | None = None
    has_levels: bool | None = None
    levels: list[AchievementLevel] | None = Field(default=None, max_length=100)

    @field_validator("levels")
    @classmethod
    def levels_are_consecutive(
        cls, value: list[AchievementLevel] | None
    ) -> list[AchievementLevel] | None:
        return validate_achievement_levels(value)

    @model_validator(mode="after")
    def levels_match_mode(self) -> "AchievementUpdate":
        if self.has_levels is False and self.levels:
            raise ValueError("Achievement without levels cannot contain levels")
        return self


class AchievementView(AchievementCreate):
    id: int


class AchievementAwardRequest(BaseModel):
    user_id: int = Field(gt=0)
    reason: str = Field(min_length=2, max_length=1000)


class AchievementAward(BaseModel):
    id: int
    achievement_id: int
    user_id: int
    reason: str
    action: Literal["granted", "promoted"] = "granted"
    current_level: int = 1
    max_level: int = 1
    has_levels: bool = True
    achievement_title: str = ""
    current_level_label: str = ""
    current_image_url: str | None = None
    awarded_at: datetime
    revoked_at: datetime | None = None


class AchievementAwardHistory(BaseModel):
    id: int
    action: Literal["granted", "promoted", "revoked"]
    level: int
    reason: str
    actor_id: int | None = None
    actor_name: str | None = None
    created_at: datetime


class AchievementAwardDetails(AchievementAward):
    history: list[AchievementAwardHistory] = Field(default_factory=list)
