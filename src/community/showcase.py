from __future__ import annotations

from datetime import datetime
from typing import Literal, Protocol
from urllib.parse import urlparse

from pydantic import BaseModel, Field, field_validator, model_validator

from services.audit import AdminAuditService
from .attendance import UserLookup


MentorAvailability = Literal["open", "limited", "closed"]
ContentStatus = Literal["draft", "published", "archived"]
MentorshipRequestStatus = Literal[
    "submitted",
    "matching",
    "contacted",
    "accepted",
    "completed",
    "rejected",
    "withdrawn",
]


def normalize_mentor_slug(value: object) -> object:
    if not isinstance(value, str):
        return value
    return value.strip().lower().lstrip("@").replace("_", "-")


class MentorLink(BaseModel):
    label: str = Field(min_length=1, max_length=128)
    url: str = Field(min_length=1, max_length=2048)

    @field_validator("url")
    @classmethod
    def validate_url(cls, value: str) -> str:
        parsed = urlparse(value)
        if parsed.scheme in {"https", "tg"} and parsed.netloc:
            return value
        raise ValueError("link must be HTTPS or tg://")


class MentorSummary(BaseModel):
    id: int
    community_id: int
    slug: str
    display_name: str
    headline: str
    specialties: list[str] = Field(default_factory=list)
    formats: list[str] = Field(default_factory=list)
    availability_status: MentorAvailability
    status: ContentStatus
    photo_url: str | None = None
    source_url: str | None = None
    sort_order: int = 0


class Mentor(MentorSummary):
    bio: str
    work_experience: str
    help_topics: str
    audiences: str
    links: list[MentorLink] = Field(default_factory=list)


class AdminMentorSummary(MentorSummary):
    telegram_user_id: int | None = None
    telegram_user_name: str | None = None
    telegram_username: str | None = None


class AdminMentor(Mentor):
    telegram_user_id: int | None = None
    telegram_user_name: str | None = None
    telegram_username: str | None = None


class MentorCreate(BaseModel):
    community_id: int = Field(default=1, gt=0)
    slug: str = Field(pattern=r"^[a-z0-9][a-z0-9-]{1,79}$")
    display_name: str = Field(min_length=2, max_length=256)
    headline: str = Field(default="", max_length=500)
    bio: str = Field(default="", max_length=20_000)
    work_experience: str = Field(default="", max_length=20_000)
    help_topics: str = Field(default="", max_length=20_000)
    audiences: str = Field(default="", max_length=5_000)
    specialties: list[str] = Field(default_factory=list, max_length=30)
    formats: list[str] = Field(default_factory=list, max_length=20)
    links: list[MentorLink] = Field(default_factory=list, max_length=20)
    availability_status: MentorAvailability = "open"
    status: ContentStatus = "draft"
    photo_url: str | None = Field(default=None, max_length=2048)
    source_url: str | None = Field(default=None, max_length=2048)
    sort_order: int = Field(default=0, ge=-10_000, le=10_000)
    telegram_user_id: int | None = Field(default=None, gt=0)

    _normalize_slug = field_validator("slug", mode="before")(normalize_mentor_slug)


class MentorUpdate(BaseModel):
    slug: str | None = Field(default=None, pattern=r"^[a-z0-9][a-z0-9-]{1,79}$")
    display_name: str | None = Field(default=None, min_length=2, max_length=256)
    headline: str | None = Field(default=None, max_length=500)
    bio: str | None = Field(default=None, max_length=20_000)
    work_experience: str | None = Field(default=None, max_length=20_000)
    help_topics: str | None = Field(default=None, max_length=20_000)
    audiences: str | None = Field(default=None, max_length=5_000)
    specialties: list[str] | None = Field(default=None, max_length=30)
    formats: list[str] | None = Field(default=None, max_length=20)
    links: list[MentorLink] | None = Field(default=None, max_length=20)
    availability_status: MentorAvailability | None = None
    status: ContentStatus | None = None
    photo_url: str | None = Field(default=None, max_length=2048)
    source_url: str | None = Field(default=None, max_length=2048)
    sort_order: int | None = Field(default=None, ge=-10_000, le=10_000)
    telegram_user_id: int | None = Field(default=None, gt=0)

    _normalize_slug = field_validator("slug", mode="before")(normalize_mentor_slug)


class MentorshipRequestCreate(BaseModel):
    mentor_id: int | None = Field(default=None, gt=0)
    goal: str = Field(min_length=10, max_length=2_000)
    context: str = Field(default="", max_length=5_000)
    preferred_format: str = Field(default="", max_length=256)
    visit_id: str | None = Field(default=None, pattern=r"^[a-z0-9-]{1,64}$")


class MentorshipRequestUpdate(BaseModel):
    status: MentorshipRequestStatus | None = None
    mentor_id: int | None = Field(default=None, gt=0)
    admin_note: str | None = Field(default=None, max_length=5_000)
    manager_comment: str = Field(default="", max_length=5_000)


class MentorshipRequest(BaseModel):
    id: int
    mentor_id: int | None = None
    mentor_name: str | None = None
    user_id: int
    user_name: str | None = None
    user_username: str | None = None
    goal: str
    context: str
    preferred_format: str
    status: MentorshipRequestStatus
    handled_by: int | None = None
    created_at: datetime
    updated_at: datetime


class MentorshipRequestStage(BaseModel):
    id: int
    from_status: MentorshipRequestStatus | None = None
    to_status: MentorshipRequestStatus
    entered_at: datetime
    exited_at: datetime | None = None



class AdminMentorshipRequest(MentorshipRequest):
    admin_note: str
    mentor_telegram_user_id: int | None = None
    mentor_telegram_username: str | None = None
    manager_comment: str = ""
    stage_history: list[MentorshipRequestStage] = Field(default_factory=list)
    stage_history_complete: bool = False


class MentorshipNotification(BaseModel):
    notification_id: int
    request_id: int
    attempts: int = 1
    recipient_kind: Literal["mentor", "manager", "group"]
    recipient_chat_id: int
    message_thread_id: int | None = None
    mentor_name: str
    mentor_telegram_user_id: int | None = None
    mentor_telegram_username: str | None = None
    user_id: int
    user_name: str
    user_username: str | None = None
    goal: str
    context: str
    preferred_format: str


class MentorshipProgramSettings(BaseModel):
    community_id: int
    notification_chat_id: int | None = None
    notification_thread_id: int | None = None
    updated_by: int | None = None
    updated_at: datetime | None = None


class MentorshipProgramSettingsUpdate(BaseModel):
    notification_chat_id: int | None = None
    notification_thread_id: int | None = Field(default=None, gt=0)

    @model_validator(mode="after")
    def validate_thread(self) -> MentorshipProgramSettingsUpdate:
        if self.notification_thread_id is not None and self.notification_chat_id is None:
            raise ValueError("notification_chat_id is required for a topic")
        return self


class ShowcaseRepository(Protocol):
    async def export_mentors(self, *, community_id: int) -> list[dict[str, object]]: ...

    async def export_requests(self) -> list[dict[str, object]]: ...

    async def export_mentorship_events(self) -> list[dict[str, object]]: ...

    async def list_mentors(
        self,
        *,
        community_id: int,
        query: str | None = None,
        specialty: str | None = None,
        include_unpublished: bool = False,
    ) -> list[MentorSummary]: ...

    async def get_mentor(
        self,
        *,
        mentor_id: int | None = None,
        slug: str | None = None,
        include_unpublished: bool = False,
    ) -> Mentor | None: ...

    async def list_admin_mentors(
        self, *, community_id: int
    ) -> list[AdminMentorSummary]: ...

    async def list_admin_mentors_for_export(
        self, *, community_id: int
    ) -> list[AdminMentor]: ...


    async def get_admin_mentor(self, *, mentor_id: int) -> AdminMentor | None: ...

    async def search_users(self, query: str, limit: int = 20) -> list[UserLookup]: ...

    async def create_mentor(self, payload: MentorCreate, *, actor_id: int) -> int: ...

    async def update_mentor(
        self, mentor_id: int, payload: MentorUpdate, *, actor_id: int
    ) -> bool: ...

    async def submit_request(
        self, payload: MentorshipRequestCreate, *, user_id: int,
        track_analytics: bool = False,
    ) -> MentorshipRequest: ...

    async def list_requests(
        self, *, user_id: int | None = None, status: str | None = None
    ) -> list[AdminMentorshipRequest]: ...

    async def update_request(
        self,
        request_id: int,
        payload: MentorshipRequestUpdate,
        *,
        actor_id: int,
    ) -> AdminMentorshipRequest | None: ...

    async def withdraw_request(self, request_id: int, *, user_id: int) -> bool: ...

    async def get_program_settings(
        self, *, community_id: int = 1
    ) -> MentorshipProgramSettings: ...

    async def update_program_settings(
        self,
        payload: MentorshipProgramSettingsUpdate,
        *,
        community_id: int = 1,
        actor_id: int,
    ) -> MentorshipProgramSettings: ...


class ShowcaseService:
    def __init__(
        self, repository: ShowcaseRepository, audit: AdminAuditService
    ) -> None:
        self.repository = repository
        self.audit = audit

    async def create_mentor(
        self, payload: MentorCreate, *, actor_id: int
    ) -> AdminMentor:
        mentor_id = await self.repository.create_mentor(payload, actor_id=actor_id)
        await self.audit.record(
            actor_id=actor_id,
            action="showcase.mentor_created",
            entity_type="mentor",
            entity_id=str(mentor_id),
            details={"community_id": payload.community_id, "status": payload.status},
        )
        mentor = await self.repository.get_admin_mentor(mentor_id=mentor_id)
        if mentor is None:
            raise RuntimeError("created mentor could not be loaded")
        return mentor

    async def update_mentor(
        self, mentor_id: int, payload: MentorUpdate, *, actor_id: int
    ) -> AdminMentor | None:
        if not payload.model_fields_set:
            raise ValueError("at least one field must be provided")
        if not await self.repository.update_mentor(
            mentor_id, payload, actor_id=actor_id
        ):
            return None
        await self.audit.record(
            actor_id=actor_id,
            action="showcase.mentor_updated",
            entity_type="mentor",
            entity_id=str(mentor_id),
            details={"fields": sorted(payload.model_fields_set)},
        )
        return await self.repository.get_admin_mentor(mentor_id=mentor_id)

    async def update_request(
        self,
        request_id: int,
        payload: MentorshipRequestUpdate,
        *,
        actor_id: int,
    ) -> AdminMentorshipRequest | None:
        if not payload.model_fields_set:
            raise ValueError("at least one field must be provided")
        request = await self.repository.update_request(
            request_id, payload, actor_id=actor_id
        )
        if request is not None:
            await self.audit.record(
                actor_id=actor_id,
                action="mentorship.request_updated",
                entity_type="mentorship_request",
                entity_id=str(request_id),
                details={"fields": sorted(payload.model_fields_set)},
            )
        return request
