from __future__ import annotations

from datetime import datetime
from urllib.parse import urlsplit

from pydantic import BaseModel, Field, field_validator

from .consents import PersonalDataConsentStatus


def _secure_photo_url(value: str | None) -> str | None:
    if value is None:
        return None
    parsed = urlsplit(value)
    if (
        value != value.strip()
        or parsed.scheme != "https"
        or not parsed.hostname
        or parsed.username is not None
        or parsed.password is not None
    ):
        raise ValueError("photo_url must be an HTTPS URL without credentials")
    return value


class TelegramIdentity(BaseModel):
    id: int = Field(gt=0)
    first_name: str = Field(min_length=1, max_length=256)
    last_name: str | None = Field(default=None, max_length=256)
    username: str | None = Field(default=None, max_length=64)
    language_code: str = Field(default="ru", max_length=16)
    is_premium: bool = False
    photo_url: str | None = Field(default=None, max_length=2048)

    _photo_url_is_secure = field_validator("photo_url")(_secure_photo_url)


class RoleAssignment(BaseModel):
    role: str
    scope_type: str
    scope_id: int | None = None


class PublicProfile(BaseModel):
    """The authenticated owner's profile, including their private full name."""

    public_name: str | None = None
    fio: str | None = None
    educational_group: str | None = None
    bio: str | None = None
    communication_topics: list[str] = Field(default_factory=list)
    looking_for: list[str] = Field(default_factory=list)
    can_help_with: list[str] = Field(default_factory=list)
    mentor: bool = False
    is_alumni: bool = False
    public_profile: bool = False
    public_profile_decided: bool = False
    public_achievements: bool = True


class AuthenticatedUser(BaseModel):
    id: int
    first_name: str
    last_name: str | None = None
    username: str | None = None
    language_code: str = "ru"
    is_premium: bool = False
    photo_url: str | None = Field(default=None, max_length=2048)
    is_admin: bool = False
    roles: list[RoleAssignment] = Field(default_factory=list)
    legacy_rights: list[str] = Field(default_factory=list)
    personal_data_consent: PersonalDataConsentStatus = Field(
        default_factory=PersonalDataConsentStatus
    )
    profile: PublicProfile = Field(default_factory=PublicProfile)

    _photo_url_is_secure = field_validator("photo_url")(_secure_photo_url)


class WebSession(BaseModel):
    token: str
    expires_at: datetime
    user: AuthenticatedUser
