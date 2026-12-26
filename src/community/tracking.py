from __future__ import annotations

import re
from typing import Any, Literal, get_args

from pydantic import BaseModel, Field, ValidationInfo, field_validator, model_validator

from community.feedback import FeedbackType


from community.admin_telemetry import validate_admin_action_error


LOGIN_ACTION_PREFIXES = ("aclogin:", "cmslogin:")


def masked_login_action(normalized: str) -> str | None:
    for prefix in LOGIN_ACTION_PREFIXES:
        if normalized.startswith(prefix):
            return f"{prefix}<redacted>"
    return None


# Only commands actually handled by this bot (including its short-link router).
TRACKED_BOT_COMMANDS = frozenset({
    "start", "help", "cancel", "shorten", "chatid", "mediachat", "set_mentorship_thread",
})
# Shared with the read projection for events written before normalization.
REGCONF_KEY = re.compile(r"^regconf:(?:o[0-9]+|[0-9a-f]{32}):")


def canonical_button_action(action: str) -> str:
    """Drop profile form state and registration instance keys, not the button press."""
    if action.startswith("pf_mj:"):
        return "pf_mj"
    return REGCONF_KEY.sub("regconf:id:", action)


CREDIT_FUNNEL_EVENTS = frozenset({
    "perezachet_opened", "perezachet_draft_saved", "perezachet_submitted",
    "perezachet_subject_submitted",
})
SERVER_OUTCOME_EVENTS = frozenset({"checkin_succeeded", "application_withdrawn"})

ANALYTICS_EVENT_NAMES = frozenset(
    {
        *CREDIT_FUNNEL_EVENTS,
        *SERVER_OUTCOME_EVENTS,
        "consent_completed",
        "admin_action_error",
        "mini_app_opened",
        "tab_opened",
        "event_opened",
        "event_planned",
        "event_unplanned",
        "application_submitted",
        "knowledge_opened",
        "mentor_opened",
        "mentorship_section_opened",
        "mentorship_form_opened",
        "mentorship_form_interacted",
        "member_profile_opened",
        "checkin_attempted",
        "next_step_shown",
        "next_step_opened",
        "club_followed",
        "course_followed",
        "mentorship_requested",
        "feedback_submitted",
        "team_interest_submitted",
        "mini_app_performance",
        "mini_app_web_vital",
        "academic_credit_opened",
        "academic_credit_submitted",
        "academic_credit_selection_submitted",
        "consent_accepted",
        "admin_error",
        "bot_started",
        "bot_command_used",
        "bot_button_clicked",
        "bot_message_received",
    }
)

ALLOWED_PROPERTIES = frozenset(
    {
        "result",
        "reason_code",
        "application_status",
        "target_type",
        "mentor_slug",
        "card_position",
        "matching",
        "form_element",
        "visit_id",
        "attendance_id",
        "awarded_points",
        "already_checked_in",
        "ready_ms",
        "auth_ms",
        "content_ms",
        "content_ready_ms",
        "fcp_ms",
        "lcp_ms",
        "ttfb_ms",
        "transfer_kb",
        "connection_type",
        "platform",
        "version",
        "cached",
        "latency_ms",
        "content_type",
        "metric_name",
        "metric_value",
        "metric_rating",
        "navigation_type",
        "channel",
        "section",
        "status_code",
    }
)
SAFE_CODE = re.compile(r"^[a-z0-9][a-z0-9_.:-]{0,63}$")
SENSITIVE_KEYS = frozenset(
    {"init_data", "initdata", "bot_token", "token", "message", "goal", "note"}
)


class UnknownAnalyticsEventError(ValueError):
    pass


class AnalyticsEventCreate(BaseModel):
    event_name: str = Field(min_length=2, max_length=64)
    schema_version: int = Field(default=1, ge=1, le=1)
    community_id: int = Field(default=1, gt=0)
    surface: Literal["mini_app", "bot"] = "mini_app"
    action: str | None = Field(default=None, max_length=64)
    telegram_update_id: int | None = Field(default=None, ge=0)
    entity_type: str | None = Field(default=None, max_length=64)
    entity_id: str | None = Field(default=None, max_length=128)
    campaign_id: int | None = Field(default=None, gt=0)
    occurrence_id: int | None = Field(default=None, gt=0)
    series_id: int | None = Field(default=None, gt=0)
    club_id: int | None = Field(default=None, gt=0)
    article_id: int | None = Field(default=None, gt=0)
    source: str | None = Field(default=None, max_length=64)
    medium: str | None = Field(default=None, max_length=64)
    attribution_campaign: str | None = Field(default=None, max_length=96)
    content: str | None = Field(default=None, max_length=96)
    delivery_id: str | None = Field(default=None, max_length=128)
    properties: dict[str, Any] = Field(default_factory=dict)

    @field_validator(
        "entity_type",
        "source",
        "medium",
        "attribution_campaign",
        "content",
        "delivery_id",
        "action",
    )
    @classmethod
    def safe_code(cls, value: str | None, info: ValidationInfo) -> str | None:
        if value is None:
            return None
        normalized = value.strip().lower()
        if info.field_name == "action" and (masked := masked_login_action(normalized)):
            return masked
        if info.field_name == "action" and info.data.get("event_name") == "bot_button_clicked":
            normalized = canonical_button_action(normalized)
        if not SAFE_CODE.fullmatch(normalized):
            raise ValueError("analytics attribution contains unsafe characters")
        return normalized

    @model_validator(mode="after")
    def validate_action(self) -> "AnalyticsEventCreate":
        if self.event_name == "bot_command_used" and self.action not in TRACKED_BOT_COMMANDS:
            raise ValueError("untracked bot command")
        elif self.event_name == "feedback_submitted":
            # Cached event-card clients omitted action. That form only submits feedback.
            if self.action is None and self.entity_type == "event":
                self.action = "feedback"
            if self.action not in get_args(FeedbackType):
                raise ValueError("feedback_submitted requires action feedback or bug_report")
        return self

    @model_validator(mode="after")
    def validate_properties(self) -> "AnalyticsEventCreate":
        # New product events have closed, typed contracts. Do not allow arbitrary
        # properties on unrelated legacy events, especially path-shaped strings.
        props = self.properties
        if self.event_name in CREDIT_FUNNEL_EVENTS:
            if props:
                raise ValueError("credit funnel events do not accept properties")
            return self
        if self.event_name == "consent_completed":
            if props.keys() != {"accepted", "profile_visible"} or not all(
                type(value) is bool for value in props.values()
            ):
                raise ValueError("consent completion requires two boolean decisions")
            return self
        if self.event_name == "checkin_succeeded":
            if (props.keys() != {"channel", "has_active_application"}
                    or props["channel"] not in ("mini_app_qr", "bot_photo", "manual")
                    or type(props["has_active_application"]) is not bool):
                raise ValueError("invalid check-in outcome")
            return self
        if self.event_name == "application_withdrawn":
            if (props.keys() != {"event_id", "is_team"} or type(props["is_team"]) is not bool
                    or type(props["event_id"]) is not int or props["event_id"] <= 0):
                raise ValueError("invalid withdrawal outcome")
            return self
        if self.event_name == "admin_action_error":
            validate_admin_action_error(props)
            if any(getattr(self, name) is not None for name in (
                "action", "entity_type", "entity_id", "source", "medium",
                "attribution_campaign", "content", "delivery_id", "campaign_id",
                "occurrence_id", "series_id", "club_id", "article_id", "telegram_update_id",
            )) or self.surface != "mini_app":
                raise ValueError("admin errors accept only their safe property contract")
            return self
        if len(self.properties) > 12:
            raise ValueError("too many analytics properties")
        unknown = set(self.properties) - ALLOWED_PROPERTIES
        sensitive = {key.lower() for key in self.properties}.intersection(
            SENSITIVE_KEYS
        )
        if sensitive:
            raise ValueError("sensitive analytics properties are forbidden")
        if unknown:
            raise ValueError(
                f"unknown analytics properties: {', '.join(sorted(unknown))}"
            )
        for key, value in self.properties.items():
            if value is not None and not isinstance(value, (bool, int, float, str)):
                raise ValueError(f"analytics property {key} must be scalar")
            if isinstance(value, str) and not SAFE_CODE.fullmatch(value.lower()):
                raise ValueError(f"analytics property {key} must be a safe code")
        return self

    def ensure_known_event(self) -> None:
        if self.event_name not in ANALYTICS_EVENT_NAMES:
            raise UnknownAnalyticsEventError("unknown analytics event")
