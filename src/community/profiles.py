from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field, field_validator

from utils.profanity import validate_clean_text

from .collaboration import (
    CAN_HELP_WITH_OPTIONS,
    LOOKING_FOR_OPTIONS,
    CollaborationTag,
    normalize_selection,
)


class ProfileUpdate(BaseModel):
    public_name: str | None = Field(default=None, max_length=256)
    fio: str | None = Field(default=None, max_length=256)
    educational_group: str | None = Field(default=None, max_length=100)
    bio: str | None = Field(default=None, max_length=2000)
    communication_topics: list[str] | None = Field(default=None, max_length=20)
    looking_for: list[str] | None = Field(default=None, max_length=4)
    can_help_with: list[str] | None = Field(default=None, max_length=4)
    mentor: bool | None = None
    is_alumni: bool | None = None
    public_profile: bool | None = None
    public_achievements: bool | None = None

    @field_validator("public_name", "fio")
    @classmethod
    def normalize_names(cls, value: str | None) -> str | None:
        if value is None:
            return None
        return " ".join(value.split()) or None

    @field_validator("looking_for")
    @classmethod
    def looking_for_is_supported(cls, value: list[str] | None) -> list[str] | None:
        return normalize_selection(value, LOOKING_FOR_OPTIONS)

    @field_validator("can_help_with")
    @classmethod
    def can_help_with_is_supported(cls, value: list[str] | None) -> list[str] | None:
        return normalize_selection(value, CAN_HELP_WITH_OPTIONS)

    @field_validator("public_name")
    @classmethod
    def _validate_public_name(cls, value: str | None) -> str | None:
        return validate_clean_text(value, field_label="Отображаемое имя")

    @field_validator("fio")
    @classmethod
    def _validate_fio(cls, value: str | None) -> str | None:
        return validate_clean_text(value, field_label="ФИО", strict=False)

    @field_validator("educational_group")
    @classmethod
    def _validate_educational_group(cls, value: str | None) -> str | None:
        return validate_clean_text(value, field_label="Учебная группа")

    @field_validator("bio")
    @classmethod
    def _validate_bio(cls, value: str | None) -> str | None:
        return validate_clean_text(value, field_label="Описание профиля")

    @field_validator("communication_topics")
    @classmethod
    def _validate_communication_topics(cls, value: list[str] | None) -> list[str] | None:
        if value is None:
            return None
        return [
            validate_clean_text(topic, field_label="Тема общения") or ""
            for topic in value
        ]


class ProfileVisibilityDecision(BaseModel):
    public_profile: bool


ProfileVisibilitySource = Literal[
    "mini_app_onboarding", "mini_app_settings", "bot_onboarding"
]


class PublicAchievement(BaseModel):
    slug: str
    title: str
    description: str
    image_url: str | None = None
    has_levels: bool = True
    level: int = 1
    level_label: str = ""
    reason: str = ""
    awarded_at: str


class PublicMemberProfile(BaseModel):
    user_id: int
    display_name: str
    username: str | None = None
    educational_group: str | None = None
    bio: str | None = None
    communication_topics: list[str] = Field(default_factory=list)
    looking_for: list[CollaborationTag] = Field(default_factory=list)
    can_help_with: list[CollaborationTag] = Field(default_factory=list)
    mentor: bool = False
    community_roles: list[str] = Field(default_factory=list)
    achievements: list[PublicAchievement] = Field(default_factory=list)
