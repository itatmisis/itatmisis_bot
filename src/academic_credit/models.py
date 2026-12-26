from __future__ import annotations

import re
from datetime import UTC, date, datetime, timedelta
from typing import Literal
from urllib.parse import urlsplit
from uuid import UUID
from zoneinfo import ZoneInfo

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


class CreditError(Exception):
    def __init__(self, message: str, status: int = 409):
        super().__init__(message)
        self.status = status


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


def key(value: str) -> str:
    return re.sub(r"\s+", " ", value.strip().casefold().replace("ё", "е"))


def now() -> datetime:
    return datetime.now(UTC)


def late_days(won_on: str, submitted_at: datetime) -> int:
    return max(
        0,
        (
            submitted_at.astimezone(ZoneInfo("Europe/Moscow")).date()
            - date.fromisoformat(won_on)
            - timedelta(days=7)
        ).days,
    )


class Member(Input):
    user_id: int = Field(gt=0)
    achievements: bool = True
    subjects: bool = True
    notify_uploads: bool = False


class Campaign(Input):
    title: str = Field(min_length=3, max_length=150)
    starts_on: date
    ends_on: date
    accepting: bool = False
    rules: str = Field(min_length=10, max_length=30000)
    members: list[Member] = Field(default_factory=list, max_length=30)
    artifact_required: bool = True
    selection_before_review: bool = False
    selection_notify_on_open: bool = True
    order_date: str = ""
    order_number: str = ""
    signatory: str = "С.В. Солодов"
    session_label: str = "сессии"
    restricted_wording: str = "Рекомендовать лекторам учесть результаты студентов в соответствии с указанными условиями."

    @model_validator(mode="after")
    def valid_period(self):
        if self.ends_on < self.starts_on:
            raise ValueError("Дата окончания раньше начала")
        if len({m.user_id for m in self.members}) != len(self.members):
            raise ValueError("Член комиссии указан дважды")
        if self.accepting and not any(m.achievements for m in self.members):
            raise ValueError("Назначьте комиссию по достижениям")
        return self


class CampaignSave(Input):
    version: int = Field(ge=0)
    campaign: Campaign


class Gate(Input):
    version: int
    action: Literal["open", "close", "schedule"]
    opens_at: datetime | None = None
    closes_at: datetime | None = None
    allow_pending: bool | None = None
    notify_students: bool | None = None

    @model_validator(mode="after")
    def valid_time(self):
        for value in (self.opens_at, self.closes_at):
            if value and value.tzinfo is None:
                raise ValueError("Укажите часовой пояс")
        if self.action == "schedule" and (not self.opens_at or self.opens_at <= now()):
            raise ValueError("Укажите будущее время открытия")
        if self.closes_at and self.closes_at <= (self.opens_at or now()):
            raise ValueError("Окончание приёма должно быть позже открытия")
        return self


class Access(Input):
    user_id: int = Field(gt=0)
    role: Literal["administrator", "reviewer", "reader"]
    all_students: bool = False
    groups: list[str] = Field(default_factory=list, max_length=500)
    student_ids: list[UUID] = Field(default_factory=list, max_length=500)
    departments: list[str] = Field(default_factory=list, max_length=100)
    can_download: bool = False
    all_submissions: bool = False


class Catalog(Input):
    name: str = Field(min_length=2, max_length=300)
    teacher: str = Field(default="", max_length=200)
    event_type: Literal["hackathon", "sport", "ml", "other"] = "hackathon"
    held_on: str = ""
    website: str = Field(default="", max_length=2048)
    participants: str = Field(default="", max_length=300)
    prize_pool: str = Field(default="", max_length=300)
    conditions: str = Field(default="", max_length=10000)
    restricted: bool = False
    benefit: str = Field(default="Отлично / зачтено", max_length=1000)
    groups: list[str] = Field(default_factory=list, max_length=100)
    aliases: list[str] = Field(default_factory=list, max_length=30)

    @field_validator("aliases")
    @classmethod
    def clean_aliases(cls, value: list[str]) -> list[str]:
        seen: set[str] = set()
        result: list[str] = []
        for raw in value:
            cleaned = str(raw).strip()
            if not cleaned:
                continue
            norm = key(cleaned)
            if norm and norm not in seen:
                seen.add(norm)
                result.append(cleaned[:300])
        return result

    @field_validator("website")
    @classmethod
    def valid_url(cls, value):
        return http_url(value) if value else value

    @model_validator(mode="after")
    def has_conditions(self):
        if self.restricted and not self.conditions:
            raise ValueError("Укажите условия предмета")
        return self


def http_url(value: str) -> str:
    if len(value) > 2048 or any(c in value for c in ("\r", "\n", "\t")):
        raise ValueError("Ссылка слишком длинная или содержит перенос строки")
    parsed = urlsplit(value)
    if (
        parsed.scheme not in ("https", "http")
        or not parsed.hostname
        or parsed.username
        or parsed.password
    ):
        raise ValueError("Укажите полную ссылку http(s) без пароля")
    if parsed.hostname in ("localhost", "127.0.0.1", "::1"):
        raise ValueError("Локальная ссылка недоступна комиссии")
    return value


MAX_ACHIEVEMENT_FILES = 20
EVIDENCE_CATEGORIES = {"diploma", "other"}


class Achievement(Input):
    achievement_type: Literal["victory", "participation"] = "victory"
    name: str = Field(min_length=3, max_length=200)
    educational_group: str = Field(min_length=2, max_length=100)
    email: str = Field(default="", max_length=254)
    competition_id: UUID | None = None
    won_on: date | None = None
    result: str = Field(default="", max_length=2000)
    description: str = Field(default="", max_length=15000)
    role: str = Field(default="", max_length=1000)
    team: str = Field(default="", max_length=300)
    track: str = Field(default="", max_length=300)
    artifacts: list[str] = Field(default_factory=list, max_length=15)
    artifact_text: str = Field(default="", max_length=15000)
    file_ids: list[UUID] = Field(default_factory=list, max_length=MAX_ACHIEVEMENT_FILES)
    file_categories: dict[UUID, Literal["diploma", "presentation", "photo", "other"]] = Field(
        default_factory=dict, max_length=MAX_ACHIEVEMENT_FILES
    )
    primary_file_id: UUID | None = None
    accepted_rules_version: int | None = None

    @field_validator("artifacts")
    @classmethod
    def links(cls, value):
        return [http_url(v) for v in value if v]


class AchievementSave(Input):
    id: UUID
    campaign_id: int
    version: int = Field(ge=0)
    data: Achievement
    submit: bool = False


class SubjectSave(Input):
    id: UUID
    parent_id: UUID
    version: int = Field(ge=0)
    course_id: UUID
    course_version: int
    accepted_rules_version: int
    accepted_conditions: bool
    evidence: str = Field(default="", max_length=10000)


class TrialSubjectSave(SubjectSave):
    proposed_course: Catalog | None = None


class Review(Input):
    version: int
    decision: Literal["approve", "revision", "reject"]
    reason: str = Field(default="", max_length=5000)
    changes: str = Field(default="", max_length=5000)

    @model_validator(mode="after")
    def reasons(self):
        if self.decision != "approve" and not self.reason:
            raise ValueError("Укажите причину")
        if self.decision == "revision" and not self.changes:
            raise ValueError("Укажите, что нужно исправить")
        return self


class VersionAction(Input):
    version: int


class ConditionCheck(VersionAction):
    evidence: str = Field(min_length=3, max_length=10000)


def review_state(decisions: list[str], condition_ok: bool = True) -> str:
    if "reject" in decisions:
        return "rejected"
    if "revision" in decisions:
        return "revision"
    if decisions and all(d == "approve" for d in decisions) and condition_ok:
        return "approved"
    return "review"


def can_preapprove(decisions: list[str]) -> bool:
    return (
        len(decisions) >= 2
        and decisions.count("approve") == len(decisions) - 1
        and decisions.count("pending") == 1
    )


def appendix(source: str, data: dict) -> int:
    if data.get("course", {}).get("restricted"):
        return 3
    return (
        1
        if source in ("acm", "section")
        or data.get("competition", {}).get("event_type") == "sport"
        else 2
    )


def achievement_label(source: str, data: dict) -> str:
    if data.get("achievement_type") == "participation":
        return "Участие в спортивном программировании — ACM MISIS"
    if source == "student":
        return "Победа / призовое место"
    return {"acm": "Активность ACM MISIS", "section": "Активность в секции"}.get(source, "Утверждённый список")
