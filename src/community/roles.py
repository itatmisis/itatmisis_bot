from __future__ import annotations

from typing import Literal

from datetime import datetime

from pydantic import BaseModel, Field, model_validator

from .models import RoleAssignment


RoleName = Literal[
    "owner",
    "platform_admin",
    "community_manager",
    "content_editor",
    "media_editor",
    "event_organizer",
    "course_editor",
    "course_teacher",
    "course_admin",
    "analyst",
    "external_consultant",
    "coworking_manager",
    "mentorship_manager",
]
ScopeType = Literal["platform", "community", "campaign", "series", "event", "club"]


class RoleGrant(BaseModel):
    user_id: int = Field(gt=0)
    role: RoleName
    scope_type: ScopeType
    scope_id: int | None = Field(default=None, gt=0)

    @model_validator(mode="after")
    def validate_scope(self) -> RoleGrant:
        if self.scope_type == "platform" and self.scope_id is not None:
            raise ValueError("platform scope must not have scope_id")
        if self.scope_type != "platform" and self.scope_id is None:
            raise ValueError("resource scope requires scope_id")
        if self.role in {"owner", "platform_admin"} and self.scope_type != "platform":
            raise ValueError("owner and platform_admin must use platform scope")
        if self.role == "external_consultant" and (self.scope_type != "community" or self.scope_id != 1):
            raise ValueError("Внешнего консультанта можно назначить только на сообщество ITAM")
        if self.role == "coworking_manager" and self.scope_type != "community":
            raise ValueError("coworking_manager must use community scope")
        if self.role == "mentorship_manager" and self.scope_type != "community":
            raise ValueError("mentorship_manager must use community scope")
        if self.role == "media_editor" and self.scope_type != "community":
            raise ValueError("media_editor must use community scope")
        if self.role == "course_teacher" and self.scope_type != "series":
            raise ValueError("course_teacher must use series scope")
        if self.role == "course_admin" and self.scope_type not in {
            "community",
            "series",
        }:
            raise ValueError("course_admin must use community or series scope")
        return self


class RoleAssignmentView(RoleAssignment):
    id: int
    user_id: int
    granted_by: int | None


class AdminUserSummary(BaseModel):
    id: int
    display_name: str
    username: str | None = None
    photo_url: str | None = Field(default=None, max_length=2048)
    educational_group: str | None = None
    is_bot_admin: bool = False
    legacy_rights: list[str] = Field(default_factory=list)
    roles: list[RoleAssignmentView] = Field(default_factory=list)
    is_current: bool = False


class RoleReviewCreate(BaseModel):
    note: str = Field(default="", max_length=2000)


class RoleReviewStatus(BaseModel):
    community_id: int
    active_assignment_count: int
    last_reviewed_at: datetime | None = None
    last_reviewed_by: int | None = None
    last_review_note: str = ""
