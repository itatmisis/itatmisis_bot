from __future__ import annotations

from datetime import date
from typing import Literal
from urllib.parse import urlparse

from pydantic import BaseModel, Field, field_validator, model_validator


ActivityOrigin = Literal["unknown", "own", "partner", "external"]
UnitType = Literal["club", "program", "platform_unit"]


class OrganizationUnitSummary(BaseModel):
    id: int
    slug: str
    title: str
    unit_type: UnitType
    lifecycle_status: Literal["draft", "active", "paused", "archived"]
    logo_url: str | None = None
    canonical_url: str | None = None


class PartnerSummary(BaseModel):
    id: int
    slug: str
    title: str
    partner_type: str
    url: str | None = None
    status: str


class ActivityTypeSummary(BaseModel):
    id: int
    slug: str
    title: str


class SemesterSummary(BaseModel):
    id: int
    slug: str
    title: str
    status: str


class AttributionCatalog(BaseModel):
    units: list[OrganizationUnitSummary] = Field(default_factory=list)
    partners: list[PartnerSummary] = Field(default_factory=list)
    activity_types: list[ActivityTypeSummary] = Field(default_factory=list)
    semesters: list[SemesterSummary] = Field(default_factory=list)


def _optional_https_url(value: str | None) -> str | None:
    if value is None or value == "":
        return None
    parsed = urlparse(value)
    if parsed.scheme != "https" or not parsed.netloc or parsed.username is not None:
        raise ValueError("URL must be an absolute HTTPS URL without credentials")
    return value


class OrganizationUnitCreate(BaseModel):
    community_id: int = Field(default=1, gt=0)
    slug: str = Field(pattern=r"^[a-z0-9][a-z0-9_-]{1,79}$")
    title: str = Field(min_length=2, max_length=256)
    unit_type: UnitType = "club"
    lifecycle_status: Literal["draft", "active", "paused"] = "active"
    starts_on: date | None = None
    ends_on: date | None = None
    canonical_url: str | None = Field(default=None, max_length=1000)
    logo_url: str | None = Field(default=None, max_length=1000)

    _canonical_url = field_validator("canonical_url")(_optional_https_url)
    _logo_url = field_validator("logo_url")(_optional_https_url)

    @model_validator(mode="after")
    def validate_dates(self) -> "OrganizationUnitCreate":
        if self.starts_on and self.ends_on and self.ends_on < self.starts_on:
            raise ValueError("ends_on must not precede starts_on")
        return self


class PartnerCreate(BaseModel):
    community_id: int = Field(default=1, gt=0)
    slug: str = Field(pattern=r"^[a-z0-9][a-z0-9_-]{1,79}$")
    title: str = Field(min_length=2, max_length=256)
    partner_type: Literal[
        "organization", "university_unit", "company", "community", "other"
    ] = "organization"
    url: str | None = Field(default=None, max_length=1000)
    status: Literal["draft", "active"] = "active"

    _url = field_validator("url")(_optional_https_url)


class AttributionFields(BaseModel):
    activity_origin: ActivityOrigin = "unknown"
    activity_type_id: int | None = Field(default=None, gt=0)
    semester_id: int | None = Field(default=None, gt=0)
    lead_club_id: int | None = Field(default=None, gt=0)
    participating_club_ids: list[int] = Field(default_factory=list, max_length=30)
    partner_ids: list[int] = Field(default_factory=list, max_length=30)

    @model_validator(mode="after")
    def normalize_relations(self) -> "AttributionFields":
        self.participating_club_ids = sorted(set(self.participating_club_ids))
        self.partner_ids = sorted(set(self.partner_ids))
        if self.lead_club_id in self.participating_club_ids:
            self.participating_club_ids.remove(self.lead_club_id)
        if self.activity_origin == "partner" and not self.partner_ids:
            raise ValueError("partner activity requires at least one partner")
        return self

    def validate_for_publication(self, *, has_campaign: bool = False) -> None:
        if self.activity_origin == "unknown":
            raise ValueError("activity origin is required before publication")
        if self.activity_type_id is None:
            raise ValueError("activity type is required before publication")
        if self.lead_club_id is None:
            raise ValueError("lead club or unit is required before publication")
        if self.semester_id is None and not has_campaign:
            raise ValueError("campaign or semester is required before publication")


class ActivityAttribution(AttributionFields):
    activity_type_title: str | None = None
    semester_title: str | None = None
    units: list[OrganizationUnitSummary] = Field(default_factory=list)
    partners: list[PartnerSummary] = Field(default_factory=list)

    @property
    def is_external(self) -> bool:
        return self.activity_origin == "external"


class AttributionBackfillItem(AttributionFields):
    entity_type: Literal["event", "series", "article"]
    entity_id: int = Field(gt=0)


class AttributionBackfillRequest(BaseModel):
    items: list[AttributionBackfillItem] = Field(min_length=1, max_length=200)


class AttributionBackfillResult(BaseModel):
    updated: int
    entity_ids: list[int]
