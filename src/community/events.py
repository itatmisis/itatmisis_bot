from __future__ import annotations

from datetime import datetime
from typing import Annotated, Literal, Protocol
from urllib.parse import urlparse

from pydantic import BaseModel, Field, StringConstraints, field_validator, model_validator

from services.audit import AdminAuditService
from community.attribution import ActivityAttribution, AttributionFields, ActivityOrigin


EventStatus = Literal["draft", "published", "cancelled", "archived"]
OccurrenceStatus = Literal["scheduled", "moved", "cancelled", "completed"]
ParticipationPolicy = Literal["open", "application", "limited"]
EventType = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=64)]
CapacityUnit = Literal["people", "teams"]
ApplicationFieldType = Literal["text", "textarea", "email", "select", "team_select"]
ApplicationFieldPrefill = Literal["none", "full_name", "telegram", "educational_group"]


def validate_moderation(policy: ParticipationPolicy, approval_required: bool) -> None:
    if policy == "application" and not approval_required:
        raise ValueError("application events require approval")
    if policy == "open" and approval_required:
        raise ValueError("open events cannot require approval")
    # Limited events may use either manual review or automatic allocation.


class EventDeletionBlocked(ValueError):
    """Raised when deleting an event would erase participant or access history."""


class ApplicationFormField(BaseModel):
    id: str = Field(pattern=r"^[a-z][a-z0-9_]{0,63}$")
    label: str = Field(min_length=1, max_length=120)
    type: ApplicationFieldType = "text"
    required: bool = True
    placeholder: str = Field(default="", max_length=240)
    help_text: str = Field(default="", max_length=500)
    prefill: ApplicationFieldPrefill = "none"
    options: list[str] = Field(default_factory=list, max_length=50)
    email_domain: str | None = Field(default=None, max_length=128)

    @model_validator(mode="after")
    def validate_configuration(self) -> "ApplicationFormField":
        normalized_options = [item.strip() for item in self.options if item.strip()]
        if len(normalized_options) != len(set(normalized_options)):
            raise ValueError("field options must be unique")
        if self.type == "select" and not normalized_options:
            raise ValueError("select fields require at least one option")
        if self.type != "select" and normalized_options:
            raise ValueError("only select fields can define options")
        self.options = normalized_options
        if self.email_domain:
            normalized_domain = self.email_domain.strip().lower().lstrip("@")
            if self.type != "email":
                raise ValueError("email_domain is only allowed for email fields")
            if not normalized_domain or "." not in normalized_domain:
                raise ValueError("email_domain must be a valid domain")
            self.email_domain = normalized_domain
        return self


def validate_application_form(
    fields: list[ApplicationFormField],
) -> list[ApplicationFormField]:
    ids = [field.id for field in fields]
    if len(ids) != len(set(ids)):
        raise ValueError("application form field ids must be unique")
    return fields


def _aware(value: datetime) -> datetime:
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError("datetime must include a timezone")
    return value


def _https_url(value: str | None) -> str | None:
    if value is None:
        return None
    normalized = value.strip()
    if not normalized:
        return None
    parsed = urlparse(normalized)
    if parsed.scheme == "https" and parsed.netloc:
        return normalized
    raise ValueError("cover image must use HTTPS")


class OccurrenceCreate(BaseModel):
    starts_at: datetime
    ends_at: datetime
    place_name: str = Field(default="", max_length=256)
    place_details: str = Field(default="", max_length=1000)

    _starts_timezone = field_validator("starts_at")(_aware)
    _ends_timezone = field_validator("ends_at")(_aware)

    @model_validator(mode="after")
    def validate_interval(self) -> "OccurrenceCreate":
        if self.ends_at <= self.starts_at:
            raise ValueError("ends_at must be later than starts_at")
        return self


class OccurrenceUpdate(BaseModel):
    starts_at: datetime | None = None
    ends_at: datetime | None = None
    place_name: str | None = Field(default=None, max_length=256)
    place_details: str | None = Field(default=None, max_length=1000)
    status: OccurrenceStatus | None = None
    change_note: str | None = Field(default=None, max_length=1000)

    @model_validator(mode="after")
    def validate_change(self) -> "OccurrenceUpdate":
        if "status" in self.model_fields_set and self.status is None:
            raise ValueError("occurrence status cannot be null")
        if (self.starts_at is None) != (self.ends_at is None):
            raise ValueError("starts_at and ends_at must be changed together")
        if self.starts_at is not None:
            _aware(self.starts_at)
            assert self.ends_at is not None
            _aware(self.ends_at)
            if self.ends_at <= self.starts_at:
                raise ValueError("ends_at must be later than starts_at")
        return self


class EventCreate(AttributionFields):
    # Creation is draft-only. Do not silently ignore a requested terminal status.
    status: Literal["draft"] = "draft"
    community_id: int = Field(gt=0)
    campaign_id: int | None = Field(default=None, gt=0)
    series_id: int | None = Field(default=None, gt=0)
    slug: str = Field(pattern=r"^[a-z0-9][a-z0-9-]{1,79}$")
    title: str = Field(min_length=2, max_length=256)
    summary: str = Field(default="", max_length=500)
    description: str = Field(default="", max_length=20_000)
    cover_image_url: str | None = Field(default=None, max_length=2048)
    event_type: EventType = "event"
    participation_policy: ParticipationPolicy = "open"
    capacity: int | None = Field(default=None, gt=0)
    capacity_unit: CapacityUnit = "people"
    approval_required: bool = False
    team_registration_enabled: bool = False
    waitlist_enabled: bool = False
    registration_open: bool = True
    feedback_open: bool = False
    rejection_message: str = Field(default="", max_length=4000)
    application_form: list[ApplicationFormField] = Field(
        default_factory=list,
        max_length=20,
    )
    base_points: int = Field(default=1, ge=0, le=1000)
    bonus_points_limit: int = Field(default=0, ge=0, le=1000)
    alumni_relevant: bool = False
    hidden_from_public: bool = False
    occurrences: list[OccurrenceCreate] = Field(min_length=1, max_length=100)

    _cover_image_https = field_validator("cover_image_url")(_https_url)
    _application_form_is_valid = field_validator("application_form")(
        validate_application_form
    )

    @model_validator(mode="after")
    def validate_policy(self) -> "EventCreate":
        if self.participation_policy == "application" and "approval_required" not in self.model_fields_set:
            self.approval_required = True
        validate_moderation(self.participation_policy, self.approval_required)
        if self.participation_policy == "open":
            if self.application_form:
                raise ValueError("open events cannot have an application form")
            if self.team_registration_enabled or self.waitlist_enabled:
                raise ValueError(
                    "open events cannot require approval, teams, or waitlist"
                )
        elif self.participation_policy == "limited" and self.capacity is None:
            raise ValueError("limited events require capacity")
        return self


class EventUpdate(BaseModel):
    campaign_id: int | None = Field(default=None, gt=0)
    series_id: int | None = Field(default=None, gt=0)
    slug: str | None = Field(
        default=None,
        pattern=r"^[a-z0-9][a-z0-9-]{1,79}$",
    )
    title: str | None = Field(default=None, min_length=2, max_length=256)
    summary: str | None = Field(default=None, max_length=500)
    description: str | None = Field(default=None, max_length=20_000)
    cover_image_url: str | None = Field(default=None, max_length=2048)
    event_type: EventType | None = None
    participation_policy: ParticipationPolicy | None = None
    capacity: int | None = Field(default=None, gt=0)
    capacity_unit: CapacityUnit | None = None
    approval_required: bool | None = None
    team_registration_enabled: bool | None = None
    waitlist_enabled: bool | None = None
    registration_open: bool | None = None
    feedback_open: bool = False
    rejection_message: str | None = Field(default=None, max_length=4000)
    application_form: list[ApplicationFormField] | None = Field(
        default=None,
        max_length=20,
    )
    base_points: int | None = Field(default=None, ge=0, le=1000)
    bonus_points_limit: int | None = Field(default=None, ge=0, le=1000)
    alumni_relevant: bool | None = None
    hidden_from_public: bool | None = None
    status: EventStatus | None = None
    activity_origin: ActivityOrigin | None = None
    activity_type_id: int | None = Field(default=None, gt=0)
    semester_id: int | None = Field(default=None, gt=0)
    lead_club_id: int | None = Field(default=None, gt=0)
    participating_club_ids: list[int] | None = Field(default=None, max_length=30)
    partner_ids: list[int] | None = Field(default=None, max_length=30)

    _cover_image_https = field_validator("cover_image_url")(_https_url)
    _application_form_is_valid = field_validator("application_form")(
        validate_application_form
    )

    @field_validator("event_type", "status", "participation_policy", "approval_required", "registration_open")
    @classmethod
    def reject_explicit_null(cls, value: str | bool | None) -> str | bool:
        if value is None:
            raise ValueError("field cannot be null; omit it to keep the current value")
        return value


class OccurrenceView(BaseModel):
    id: int
    starts_at: datetime
    ends_at: datetime
    place_name: str
    place_details: str
    status: OccurrenceStatus
    change_note: str | None = None
    planned: bool = False
    attended: bool = False


class EventSummary(BaseModel):
    id: int
    community_id: int
    campaign_id: int | None = None
    series_id: int | None = None
    series_type: Literal["course", "club", "program"] | None = None
    series_title: str | None = None
    slug: str
    title: str
    summary: str
    cover_image_url: str | None = None
    event_type: str
    participation_policy: ParticipationPolicy
    capacity: int | None = None
    capacity_unit: CapacityUnit = "people"
    approved_places: int = 0
    remaining_capacity: int | None = None
    approval_required: bool = False
    waitlist_enabled: bool = False
    registration_open: bool = True
    alumni_relevant: bool = False
    hidden_from_public: bool = False
    status: EventStatus
    attribution: ActivityAttribution = Field(default_factory=ActivityAttribution)
    next_occurrence: OccurrenceView | None = None


class EventDetails(EventSummary):
    description: str
    awaiting_confirmation_response: bool = False
    feedback_open: bool = False
    team_registration_enabled: bool
    application_form: list[ApplicationFormField] = Field(default_factory=list)
    rejection_message: str = ""
    base_points: int
    bonus_points_limit: int
    occurrences: list[OccurrenceView] = Field(default_factory=list)


class MyActivity(BaseModel):
    planned: list[EventSummary] = Field(default_factory=list)
    attended: list[EventSummary] = Field(default_factory=list)


class EventPlanView(BaseModel):
    user_id: int
    display_name: str
    username: str | None = None
    educational_group: str | None = None
    occurrence_id: int
    starts_at: datetime
    planned_at: datetime


class EventRepository(Protocol):
    async def list_event_plans(self, *, event_id: int) -> list[EventPlanView]:
        ...

    async def list_events(
        self,
        *,
        user_id: int,
        starts_from: datetime | None = None,
        starts_to: datetime | None = None,
        campaign_id: int | None = None,
        series_id: int | None = None,
    ) -> list[EventSummary]:
        ...

    async def list_admin_events(
        self,
        *,
        user_id: int,
        community_id: int,
    ) -> list[EventSummary]:
        ...

    async def get_event(
        self,
        *,
        event_id: int,
        user_id: int,
        include_unpublished: bool = False,
    ) -> EventDetails | None:
        ...

    async def create_event(self, *, payload: EventCreate, actor_id: int) -> int:
        ...

    async def update_event(self, *, event_id: int, payload: EventUpdate) -> bool:
        ...

    async def delete_event(self, *, event_id: int) -> bool:
        ...

    async def create_occurrence(
        self,
        *,
        event_id: int,
        payload: OccurrenceCreate,
    ) -> OccurrenceView | None:
        ...

    async def get_event_scope(
        self, event_id: int
    ) -> tuple[int, int | None, int | None, int | None] | None:
        ...

    async def get_approved_places(self, event_id: int) -> int:
        ...

    async def set_plan(
        self,
        *,
        occurrence_id: int,
        user_id: int,
        planned: bool,
        source: Literal["mini_app", "bot", "admin", "migration"] = "mini_app",
    ) -> bool:
        ...

    async def get_my_activity(self, *, user_id: int) -> MyActivity:
        ...

    async def update_occurrence(
        self,
        *,
        occurrence_id: int,
        payload: OccurrenceUpdate,
    ) -> OccurrenceView | None:
        ...

    async def get_occurrence_scope(
        self,
        occurrence_id: int,
    ) -> tuple[int, int, int | None, int | None, int | None] | None:
        ...


class EventService:
    def __init__(
        self,
        repository: EventRepository,
        audit: AdminAuditService,
    ) -> None:
        self.repository = repository
        self.audit = audit

    async def list_events(
        self,
        *,
        user_id: int,
        starts_from: datetime | None = None,
        starts_to: datetime | None = None,
        campaign_id: int | None = None,
        series_id: int | None = None,
    ) -> list[EventSummary]:
        if starts_from is not None:
            _aware(starts_from)
        if starts_to is not None:
            _aware(starts_to)
        if starts_from and starts_to and starts_to <= starts_from:
            raise ValueError("starts_to must be later than starts_from")
        return await self.repository.list_events(
            user_id=user_id,
            starts_from=starts_from,
            starts_to=starts_to,
            campaign_id=campaign_id,
            series_id=series_id,
        )

    async def create_event(
        self, payload: EventCreate, *, actor_id: int
    ) -> EventDetails:
        event_id = await self.repository.create_event(
            payload=payload, actor_id=actor_id
        )
        await self.audit.record(
            actor_id=actor_id,
            action="event.created",
            entity_type="event",
            entity_id=str(event_id),
            details={
                "community_id": payload.community_id,
                "participation_policy": payload.participation_policy,
                "occurrence_count": len(payload.occurrences),
                "feedback_open": payload.feedback_open,
            },
        )
        event = await self.repository.get_event(
            event_id=event_id,
            user_id=actor_id,
            include_unpublished=True,
        )
        if event is None:
            raise RuntimeError("created event could not be loaded")
        return event

    async def update_event(
        self,
        event_id: int,
        payload: EventUpdate,
        *,
        actor_id: int,
    ) -> EventDetails | None:
        if not payload.model_fields_set:
            raise ValueError("at least one field must be provided")
        current = await self.repository.get_event(
            event_id=event_id,
            user_id=actor_id,
            include_unpublished=True,
        )
        if current is None:
            return None
        policy = payload.participation_policy or current.participation_policy
        capacity = (
            payload.capacity
            if "capacity" in payload.model_fields_set
            else current.capacity
        )
        approval = (
            payload.approval_required
            if payload.approval_required is not None
            else current.approval_required
        )
        teams = (
            payload.team_registration_enabled
            if payload.team_registration_enabled is not None
            else current.team_registration_enabled
        )
        waitlist = (
            payload.waitlist_enabled
            if payload.waitlist_enabled is not None
            else current.waitlist_enabled
        )
        application_form = (
            payload.application_form
            if payload.application_form is not None
            else current.application_form
        )
        if {"participation_policy", "approval_required"} & payload.model_fields_set:
            validate_moderation(policy, approval)
        if policy == "open" and application_form:
            raise ValueError("open events cannot have an application form")
        if policy == "open" and (approval or teams or waitlist):
            raise ValueError("open events cannot require approval, teams, or waitlist")
        if policy == "limited" and capacity is None:
            raise ValueError("limited events require capacity")
        if capacity is not None:
            approved_places = await self.repository.get_approved_places(event_id)
            if capacity < approved_places:
                raise ValueError(
                    "capacity cannot be lower than already approved places"
                )
        current_attribution = current.attribution
        attribution = AttributionFields(
            activity_origin=(
                payload.activity_origin
                if payload.activity_origin is not None
                else current_attribution.activity_origin
            ),
            activity_type_id=(
                payload.activity_type_id
                if "activity_type_id" in payload.model_fields_set
                else current_attribution.activity_type_id
            ),
            semester_id=(
                payload.semester_id
                if "semester_id" in payload.model_fields_set
                else current_attribution.semester_id
            ),
            lead_club_id=(
                payload.lead_club_id
                if "lead_club_id" in payload.model_fields_set
                else current_attribution.lead_club_id
            ),
            participating_club_ids=(
                payload.participating_club_ids
                if payload.participating_club_ids is not None
                else current_attribution.participating_club_ids
            ),
            partner_ids=(
                payload.partner_ids
                if payload.partner_ids is not None
                else current_attribution.partner_ids
            ),
        )
        resulting_status = payload.status or current.status
        if resulting_status == "published":
            resulting_campaign_id = (
                payload.campaign_id
                if "campaign_id" in payload.model_fields_set
                else current.campaign_id
            )
            attribution.validate_for_publication(
                has_campaign=resulting_campaign_id is not None
            )
        updated = await self.repository.update_event(event_id=event_id, payload=payload)
        if not updated:
            return None
        await self.audit.record(
            actor_id=actor_id,
            action="event.updated",
            entity_type="event",
            entity_id=str(event_id),
            details={"fields": sorted(payload.model_fields_set)},
        )
        return await self.repository.get_event(
            event_id=event_id,
            user_id=actor_id,
            include_unpublished=True,
        )

    async def delete_event(self, event_id: int, *, actor_id: int) -> bool:
        current = await self.repository.get_event(
            event_id=event_id,
            user_id=actor_id,
            include_unpublished=True,
        )
        if current is None:
            return False
        deleted = await self.repository.delete_event(event_id=event_id)
        if not deleted:
            return False
        await self.audit.record(
            actor_id=actor_id,
            action="event.deleted",
            entity_type="event",
            entity_id=str(event_id),
            details={"title": current.title, "status": current.status},
        )
        return True

    async def create_occurrence(
        self,
        event_id: int,
        payload: OccurrenceCreate,
        *,
        actor_id: int,
    ) -> OccurrenceView | None:
        result = await self.repository.create_occurrence(
            event_id=event_id,
            payload=payload,
        )
        if result is None:
            return None
        await self.audit.record(
            actor_id=actor_id,
            action="event_occurrence.created",
            entity_type="event_occurrence",
            entity_id=str(result.id),
            details={"event_id": event_id},
        )
        return result

    async def set_plan(
        self,
        occurrence_id: int,
        *,
        user_id: int,
        planned: bool,
        source: Literal["mini_app", "bot", "admin", "migration"] = "mini_app",
    ) -> bool:
        return await self.repository.set_plan(
            occurrence_id=occurrence_id,
            user_id=user_id,
            planned=planned,
            source=source,
        )

    async def update_occurrence(
        self,
        occurrence_id: int,
        payload: OccurrenceUpdate,
        *,
        actor_id: int,
    ) -> OccurrenceView | None:
        if not payload.model_fields_set:
            raise ValueError("at least one field must be provided")
        result = await self.repository.update_occurrence(
            occurrence_id=occurrence_id,
            payload=payload,
        )
        if result is None:
            return None
        await self.audit.record(
            actor_id=actor_id,
            action="event_occurrence.updated",
            entity_type="event_occurrence",
            entity_id=str(occurrence_id),
            details={"fields": sorted(payload.model_fields_set)},
        )
        return result
