from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
import re
from typing import Literal, Protocol

from pydantic import BaseModel, Field, model_validator

from community.events import ApplicationFormField
from services.audit import AdminAuditService


ApplicationStatus = Literal[
    "submitted", "approved", "waitlisted", "rejected", "withdrawn"
]


class ParticipationError(ValueError):
    pass


@dataclass(frozen=True)
class ApplicationWithdrawal:
    community_id: int
    event_id: int
    recipients: list[int]
    is_team: bool
    changed: bool


class Application(BaseModel):
    id: int
    event_id: int
    user_id: int
    team_id: int | None = None
    team_name: str | None = None
    application_type: Literal["individual", "team"]
    status: ApplicationStatus
    declined_by_participant: bool = False
    awaiting_confirmation_response: bool = False
    note: str
    form_answers: dict[str, str] = Field(default_factory=dict)
    form_snapshot: list[ApplicationFormField] = Field(default_factory=list)
    user_display_name: str | None = None
    user_username: str | None = None
    user_educational_group: str | None = None
    created_at: datetime
    reviewed_at: datetime | None = None
    review_message: str = ""


class Team(BaseModel):
    id: int
    event_id: int
    name: str
    captain_user_id: int
    status: Literal["forming", "submitted", "approved", "rejected", "withdrawn"]
    member_user_ids: list[int] = Field(default_factory=list)
    awaiting_confirmation_count: int = 0


class ApplicationCreate(BaseModel):
    note: str = Field(default="", max_length=2000)
    answers: dict[str, str] = Field(default_factory=dict)

    @model_validator(mode="after")
    def limit_answers(self) -> "ApplicationCreate":
        if len(self.answers) > 20:
            raise ValueError("application form accepts at most 20 answers")
        if any(len(value) > 4000 for value in self.answers.values()):
            raise ValueError("application form answer is too long")
        return self


class TeamCreate(BaseModel):
    name: str = Field(min_length=2, max_length=100)
    note: str = Field(default="", max_length=2000)
    answers: dict[str, str] = Field(default_factory=dict)

    @model_validator(mode="after")
    def limit_answers(self) -> "TeamCreate":
        if len(self.answers) > 20:
            raise ValueError("application form accepts at most 20 answers")
        if any(len(value) > 4000 for value in self.answers.values()):
            raise ValueError("application form answer is too long")
        return self


NO_TEAM_VALUE = "__no_team__"
CUSTOM_TEAM_VALUE = "__custom_team__"
EMAIL_PATTERN = re.compile(r"^[^\s@]+@[^\s@]+\.[^\s@]+$")


def validate_application_answers(
    fields: list[ApplicationFormField],
    answers: dict[str, str],
    *,
    team_names: set[str],
) -> dict[str, str]:
    expected = {field.id: field for field in fields}
    unknown = set(answers) - set(expected)
    if unknown:
        raise ParticipationError(
            "В форме есть неизвестные поля. Обновите карточку мероприятия"
        )
    normalized: dict[str, str] = {}
    for field in fields:
        value = answers.get(field.id, "").strip()
        if field.required and not value:
            raise ParticipationError(f"Заполните поле «{field.label}»")
        if not value:
            continue
        if field.type == "email":
            lowered = value.lower()
            if not EMAIL_PATTERN.fullmatch(lowered):
                raise ParticipationError(
                    f"Укажите корректный адрес в поле «{field.label}»"
                )
            if field.email_domain and not lowered.endswith(f"@{field.email_domain}"):
                raise ParticipationError(
                    f"В поле «{field.label}» нужен адрес в домене @{field.email_domain}"
                )
            value = lowered
        elif field.type == "select" and value not in field.options:
            raise ParticipationError(
                f"Выберите доступный вариант в поле «{field.label}»"
            )
        elif field.type == "team_select" and value != NO_TEAM_VALUE:
            if value == CUSTOM_TEAM_VALUE or not 2 <= len(value) <= 100:
                raise ParticipationError(
                    f"Введите название команды в поле «{field.label}»"
                )
            known_team = next(
                (name for name in team_names if name.casefold() == value.casefold()),
                None,
            )
            if known_team:
                value = known_team
        normalized[field.id] = value
    return normalized


class OrganizerTeamCreate(BaseModel):
    name: str = Field(min_length=2, max_length=100)
    captain_user_id: int = Field(gt=0)


class ApplicationReview(BaseModel):
    status: Literal["approved", "waitlisted", "rejected"]
    message: str | None = Field(default=None, max_length=4000)

    @model_validator(mode="after")
    def normalize_message(self) -> "ApplicationReview":
        if self.status != "rejected":
            self.message = None
        elif self.message is not None:
            self.message = self.message.strip() or None
        return self


class ParticipationRepository(Protocol):
    async def apply_individual(
        self,
        *,
        event_id: int,
        user_id: int,
        note: str,
        answers: dict[str, str],
    ) -> Application:
        ...

    async def create_team(
        self,
        *,
        event_id: int,
        captain_user_id: int,
        name: str,
        note: str,
        answers: dict[str, str],
    ) -> tuple[Team, Application]:
        ...

    async def update_application(
        self,
        *,
        application_id: int,
        user_id: int,
        note: str,
        answers: dict[str, str],
    ) -> Application | None:
        ...

    async def withdraw(
        self, *, application_id: int, user_id: int
    ) -> ApplicationWithdrawal | None:
        ...

    async def list_user_applications(self, *, user_id: int) -> list[Application]:
        ...

    async def list_event_applications(self, *, event_id: int) -> list[Application]:
        ...

    async def review_application(
        self,
        *,
        application_id: int,
        status: ApplicationStatus,
        reviewed_by: int,
        message: str | None,
    ) -> Application | None:
        ...

    async def add_team_member(
        self,
        *,
        team_id: int,
        user_id: int,
        actor_id: int,
    ) -> Team | None:
        ...

    async def list_event_teams(self, *, event_id: int) -> list[Team]:
        ...

    async def organizer_create_team(
        self,
        *,
        event_id: int,
        name: str,
        captain_user_id: int,
    ) -> tuple[Team, Application]:
        ...

    async def get_event_scope(
        self,
        event_id: int,
    ) -> tuple[int, int | None, int | None, int | None] | None:
        ...

    async def get_application_event_id(self, application_id: int) -> int | None:
        ...

    async def get_team_event_id(self, team_id: int) -> int | None:
        ...


class ParticipationService:
    def __init__(
        self,
        repository: ParticipationRepository,
        audit: AdminAuditService,
    ) -> None:
        self.repository = repository
        self.audit = audit

    async def apply_individual(
        self,
        event_id: int,
        payload: ApplicationCreate,
        *,
        user_id: int,
    ) -> Application:
        return await self.repository.apply_individual(
            event_id=event_id,
            user_id=user_id,
            note=payload.note,
            answers=payload.answers,
        )

    async def create_team(
        self,
        event_id: int,
        payload: TeamCreate,
        *,
        user_id: int,
    ) -> tuple[Team, Application]:
        return await self.repository.create_team(
            event_id=event_id,
            captain_user_id=user_id,
            name=payload.name,
            note=payload.note,
            answers=payload.answers,
        )

    async def update_application(
        self,
        application_id: int,
        payload: ApplicationCreate,
        *,
        user_id: int,
    ) -> Application:
        application = await self.repository.update_application(
            application_id=application_id,
            user_id=user_id,
            note=payload.note,
            answers=payload.answers,
        )
        if application is None:
            raise ParticipationError("Заявка не найдена")
        return application

    async def review(
        self,
        application_id: int,
        payload: ApplicationReview,
        *,
        actor_id: int,
    ) -> Application:
        application = await self.repository.review_application(
            application_id=application_id,
            status=payload.status,
            reviewed_by=actor_id,
            message=payload.message,
        )
        if application is None:
            raise ParticipationError("application not found")
        await self.audit.record(
            actor_id=actor_id,
            action=f"application.{payload.status}",
            entity_type="event_application",
            entity_id=str(application_id),
            details={
                "event_id": application.event_id,
                "user_id": application.user_id,
                "has_message": bool(application.review_message),
            },
        )
        return application

    async def organizer_create_team(
        self,
        event_id: int,
        payload: OrganizerTeamCreate,
        *,
        actor_id: int,
    ) -> tuple[Team, Application]:
        team, application = await self.repository.organizer_create_team(
            event_id=event_id,
            name=payload.name,
            captain_user_id=payload.captain_user_id,
        )
        await self.audit.record(
            actor_id=actor_id,
            action="event_team.created_by_organizer",
            entity_type="event_team",
            entity_id=str(team.id),
            details={"event_id": event_id, "captain_user_id": payload.captain_user_id},
        )
        return team, application
