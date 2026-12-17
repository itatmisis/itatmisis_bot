from __future__ import annotations

from datetime import date, datetime

from typing import Literal

from pydantic import BaseModel, Field


class EventMetric(BaseModel):
    event_id: int
    title: str
    planned: int
    applications: int
    approved: int
    attended: int
    no_show: int
    views: int = 0
    activity_origin: str = "unknown"
    activity_type_id: int | None = None
    activity_type: str | None = None
    lead_club_id: int | None = None
    lead_club: str | None = None
    participating_club_ids: list[int] = Field(default_factory=list)
    partner_ids: list[int] = Field(default_factory=list)


class SourceMetric(BaseModel):
    source: str
    medium: str | None = None
    attribution_campaign: str | None = None
    content: str | None = None
    opens: int
    event_views: int
    plans: int = 0
    applications: int = 0
    attendance: int
    next_steps: int = 0


class OriginMetric(BaseModel):
    activity_origin: str
    activities: int
    views: int
    planned: int
    attended: int


class DayMetric(BaseModel):
    day: str
    views: int
    plans: int
    applications: int
    attendance: int


class AnalyticsSummary(BaseModel):
    campaign_id: int | None = None
    known_users: int
    active_users: int
    planned: int
    applications: int
    approved: int
    attended: int
    awarded_points: int
    plan_to_attendance_percent: float | None = None
    application_to_attendance_percent: float | None = None
    unique_opens: int = 0
    event_views: int = 0
    participants_2_plus: int = 0
    spontaneous_attendance: int = 0
    checkin_attempts: int = 0
    checkin_failures: int = 0
    view_to_plan_percent: float | None = None
    confirmed_to_attendance_percent: float | None = None
    festival_to_semester_14d_percent: float | None = None
    freshness_at: datetime | None = None
    timezone: str = "Europe/Moscow"
    sources: list[SourceMetric] = Field(default_factory=list)
    origins: list[OriginMetric] = Field(default_factory=list)
    days: list[DayMetric] = Field(default_factory=list)
    events: list[EventMetric] = Field(default_factory=list)


class UsageTotals(BaseModel):
    known_users: int = 0
    active_users: int = 0
    total_actions: int = 0
    bot_actions: int = 0
    mini_app_actions: int = 0
    new_users: int = 0
    planned: int = 0
    applications: int = 0
    attended: int = 0
    mentorship_requests: int = 0
    subscriptions: int = 0


class UsageDelta(BaseModel):
    active_users_percent: float | None = None
    total_actions_percent: float | None = None
    new_users_percent: float | None = None


class UsageDayMetric(BaseModel):
    day: str
    actions: int = 0
    unique_users: int = 0
    bot_actions: int = 0
    mini_app_actions: int = 0
    new_users: int = 0


class UsageActionMetric(BaseModel):
    event_name: str
    surface: str
    action: str | None = None
    actions: int = 0
    unique_users: int = 0
    previous_actions: int = 0
    change_percent: float | None = None


class UsageFunnelStep(BaseModel):
    key: str
    users: int = 0


class UsageAnalyticsDashboard(BaseModel):
    days: int
    from_at: datetime
    to_at: datetime
    timezone: str = "Europe/Moscow"
    freshness_at: datetime | None = None
    bot_tracking_started_at: datetime | None = None
    totals: UsageTotals
    deltas: UsageDelta
    daily: list[UsageDayMetric] = Field(default_factory=list)
    actions: list[UsageActionMetric] = Field(default_factory=list)
    funnel: list[UsageFunnelStep] = Field(default_factory=list)


class ConsultantUsageWeek(BaseModel):
    week: date
    surface: Literal["bot", "mini_app"]
    active_users: int
    actions: int


class ConsultantIncidentWeek(BaseModel):
    week: date
    category: Literal["deliveries", "background_jobs"]
    failures: int


class ConsultantDashboard(BaseModel):
    usage: list[ConsultantUsageWeek]
    incidents: list[ConsultantIncidentWeek]
