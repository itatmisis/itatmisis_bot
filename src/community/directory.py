from __future__ import annotations

from pydantic import BaseModel, Field

from .collaboration import CollaborationTag
from .profiles import PublicAchievement


class ClubPosition(BaseModel):
    club_id: int
    club_slug: str
    club_title: str
    title: str
    logo_url: str | None = None


class PublicMemberSummary(BaseModel):
    user_id: int
    display_name: str
    username: str | None = None
    photo_url: str | None = None
    educational_group: str | None = None
    bio: str | None = None
    communication_topics: list[str] = Field(default_factory=list)
    looking_for: list[CollaborationTag] = Field(default_factory=list)
    can_help_with: list[CollaborationTag] = Field(default_factory=list)
    mentor: bool = False
    club_positions: list[ClubPosition] = Field(default_factory=list)


class PublicMemberProfile(PublicMemberSummary):
    community_roles: list[str] = Field(default_factory=list)
    achievements: list[PublicAchievement] = Field(default_factory=list)


class ClubPageMember(BaseModel):
    user_id: int
    display_name: str
    username: str | None = None
    photo_url: str | None = None
    educational_group: str | None = None
    title: str
    sort_order: int


class AdminClubPageMember(ClubPageMember):
    assignment_id: int
    public_profile: bool = False
    visibility_decided: bool = False


class ClubMemberCandidate(BaseModel):
    user_id: int
    display_name: str
    username: str | None = None
    photo_url: str | None = None
    educational_group: str | None = None
    public_profile: bool = False
    visibility_decided: bool = False


class ClubMemberUpsert(BaseModel):
    user_id: int = Field(gt=0)
    title: str = Field(min_length=2, max_length=100)
    sort_order: int = Field(default=100, ge=0, le=10000)
