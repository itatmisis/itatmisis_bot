from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

from community.events import EventService
from community.notifications import CommunityNotificationService
from community.participation import (
    ApplicationCreate,
    ApplicationStatus,
    ParticipationError,
    ParticipationService,
)


RegistrationOutcome = Literal[
    "planned",
    "already_planned",
    "application_submitted",
    "application_approved",
    "application_waitlisted",
    "application_rejected",
    "application_withdrawn",
]


class EventRegistrationError(ValueError):
    def __init__(
        self,
        code: Literal["unavailable", "capacity_reached", "form_required"],
    ) -> None:
        self.code = code
        super().__init__(code)


@dataclass(frozen=True)
class EventRegistrationResult:
    event_id: int
    event_title: str
    outcome: RegistrationOutcome


class EventRegistrationService:
    """Idempotent registration flow used by Telegram channel deep links."""

    def __init__(
        self,
        events: EventService,
        participation: ParticipationService,
        notifications: CommunityNotificationService,
    ) -> None:
        self.events = events
        self.participation = participation
        self.notifications = notifications

    @staticmethod
    def _application_outcome(status: ApplicationStatus) -> RegistrationOutcome:
        return f"application_{status}"  # type: ignore[return-value]

    async def register(self, *, event_id: int, user_id: int) -> EventRegistrationResult:
        event = await self.events.repository.get_event(
            event_id=event_id,
            user_id=user_id,
        )
        if event is None or event.status != "published" or event.next_occurrence is None:
            raise EventRegistrationError("unavailable")
        occurrence = event.next_occurrence
        if occurrence.status == "cancelled":
            raise EventRegistrationError("unavailable")

        if event.application_form:
            raise EventRegistrationError("form_required")

        if event.participation_policy == "open":
            if occurrence.planned:
                return EventRegistrationResult(
                    event_id=event.id,
                    event_title=event.title,
                    outcome="already_planned",
                )
            exists = await self.events.set_plan(
                occurrence.id,
                user_id=user_id,
                planned=True,
                source="bot",
            )
            if not exists:
                raise EventRegistrationError("unavailable")
            await self.notifications.schedule_user_reminders(occurrence.id, user_id)
            return EventRegistrationResult(
                event_id=event.id,
                event_title=event.title,
                outcome="planned",
            )

        applications = await self.participation.repository.list_user_applications(
            user_id=user_id
        )
        existing = next(
            (application for application in applications if application.event_id == event.id),
            None,
        )
        if existing is not None and existing.status != "withdrawn":
            return EventRegistrationResult(
                event_id=event.id,
                event_title=event.title,
                outcome=self._application_outcome(existing.status),
            )

        try:
            application = await self.participation.apply_individual(
                event.id,
                ApplicationCreate(),
                user_id=user_id,
            )
        except ParticipationError as error:
            if str(error) == "event capacity has been reached":
                raise EventRegistrationError("capacity_reached") from error
            if str(error) == "application already exists":
                concurrent = next(
                    (
                        application
                        for application in await self.participation.repository.list_user_applications(
                            user_id=user_id
                        )
                        if application.event_id == event.id and application.status != "withdrawn"
                    ),
                    None,
                )
                if concurrent is not None:
                    return EventRegistrationResult(
                        event_id=event.id,
                        event_title=event.title,
                        outcome=self._application_outcome(concurrent.status),
                    )
            raise EventRegistrationError("unavailable") from error
        if application.status == "approved":
            await self.notifications.schedule_event_reminders(event.id)
        return EventRegistrationResult(
            event_id=event.id,
            event_title=event.title,
            outcome=self._application_outcome(application.status),
        )
