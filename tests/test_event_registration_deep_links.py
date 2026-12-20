from __future__ import annotations

import unittest
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock

from bot.handlers.common import _start_target_from_payload
from community.event_registration import (
    EventRegistrationError,
    EventRegistrationService,
)
from community.events import EventDetails, OccurrenceView
from community.participation import Application, ParticipationError


def event(
    *,
    policy: str = "open",
    planned: bool = False,
    application_form: list[dict[str, object]] | None = None,
) -> EventDetails:
    starts_at = datetime.now(UTC) + timedelta(days=3)
    occurrence = OccurrenceView(
        id=71,
        starts_at=starts_at,
        ends_at=starts_at + timedelta(hours=2),
        place_name="Г-513",
        place_details="",
        status="scheduled",
        planned=planned,
    )
    return EventDetails(
        id=17,
        community_id=1,
        slug="test-event",
        title="Тестовое мероприятие",
        summary="",
        event_type="event",
        participation_policy=policy,  # type: ignore[arg-type]
        status="published",
        next_occurrence=occurrence,
        description="",
        team_registration_enabled=False,
        application_form=application_form or [],
        base_points=1,
        bonus_points_limit=0,
        occurrences=[occurrence],
    )


def application(status: str = "approved") -> Application:
    return Application(
        id=5,
        event_id=17,
        user_id=42,
        application_type="individual",
        status=status,  # type: ignore[arg-type]
        note="",
        created_at=datetime.now(UTC),
    )


class EventRegistrationDeepLinkTests(unittest.IsolatedAsyncioTestCase):
    def service(self, item: EventDetails | None) -> tuple[EventRegistrationService, object, object, object]:
        events = SimpleNamespace(
            repository=SimpleNamespace(get_event=AsyncMock(return_value=item)),
            set_plan=AsyncMock(return_value=True),
        )
        participation = SimpleNamespace(
            repository=SimpleNamespace(list_user_applications=AsyncMock(return_value=[])),
            apply_individual=AsyncMock(return_value=application()),
        )
        notifications = SimpleNamespace(
            schedule_user_reminders=AsyncMock(),
            schedule_event_reminders=AsyncMock(),
        )
        return EventRegistrationService(events, participation, notifications), events, participation, notifications  # type: ignore[arg-type]

    async def test_open_event_is_added_to_plans_once_with_bot_source(self) -> None:
        service, events, _participation, notifications = self.service(event())

        result = await service.register(event_id=17, user_id=42)

        self.assertEqual(result.outcome, "planned")
        events.set_plan.assert_awaited_once_with(  # type: ignore[attr-defined]
            71,
            user_id=42,
            planned=True,
            source="bot",
        )
        notifications.schedule_user_reminders.assert_awaited_once_with(71, 42)  # type: ignore[attr-defined]

    async def test_existing_open_plan_is_idempotent(self) -> None:
        service, events, _participation, notifications = self.service(
            event(planned=True)
        )

        result = await service.register(event_id=17, user_id=42)

        self.assertEqual(result.outcome, "already_planned")
        events.set_plan.assert_not_awaited()  # type: ignore[attr-defined]
        notifications.schedule_user_reminders.assert_not_awaited()  # type: ignore[attr-defined]

    async def test_limited_event_creates_individual_application(self) -> None:
        service, _events, participation, notifications = self.service(
            event(policy="limited")
        )

        result = await service.register(event_id=17, user_id=42)

        self.assertEqual(result.outcome, "application_approved")
        participation.apply_individual.assert_awaited_once()  # type: ignore[attr-defined]
        notifications.schedule_event_reminders.assert_awaited_once_with(17)  # type: ignore[attr-defined]

    async def test_custom_form_must_be_completed_in_mini_app(self) -> None:
        service, _events, participation, notifications = self.service(
            event(
                policy="limited",
                application_form=[{"id": "name", "label": "ФИО"}],
            )
        )

        with self.assertRaises(EventRegistrationError) as raised:
            await service.register(event_id=17, user_id=42)

        self.assertEqual(raised.exception.code, "form_required")
        participation.apply_individual.assert_not_awaited()  # type: ignore[attr-defined]
        notifications.schedule_event_reminders.assert_not_awaited()  # type: ignore[attr-defined]

    async def test_existing_application_is_not_duplicated(self) -> None:
        service, _events, participation, _notifications = self.service(
            event(policy="application")
        )
        participation.repository.list_user_applications.return_value = [  # type: ignore[attr-defined]
            application("submitted")
        ]

        result = await service.register(event_id=17, user_id=42)

        self.assertEqual(result.outcome, "application_submitted")
        participation.apply_individual.assert_not_awaited()  # type: ignore[attr-defined]

    async def test_withdrawn_application_can_be_submitted_again(self) -> None:
        service, _events, participation, notifications = self.service(event(policy="limited"))
        participation.repository.list_user_applications.return_value = [  # type: ignore[attr-defined]
            application("withdrawn")
        ]

        result = await service.register(event_id=17, user_id=42)

        self.assertEqual(result.outcome, "application_approved")
        participation.apply_individual.assert_awaited_once()  # type: ignore[attr-defined]
        notifications.schedule_event_reminders.assert_awaited_once_with(17)  # type: ignore[attr-defined]

    async def test_rejected_application_cannot_be_submitted_again(self) -> None:
        service, _events, participation, _notifications = self.service(
            event(policy="application")
        )
        participation.repository.list_user_applications.return_value = [  # type: ignore[attr-defined]
            application("rejected")
        ]

        result = await service.register(event_id=17, user_id=42)

        self.assertEqual(result.outcome, "application_rejected")
        participation.apply_individual.assert_not_awaited()  # type: ignore[attr-defined]

    async def test_full_event_without_waitlist_returns_safe_error(self) -> None:
        service, _events, participation, _notifications = self.service(
            event(policy="limited")
        )
        participation.apply_individual.side_effect = ParticipationError(  # type: ignore[attr-defined]
            "event capacity has been reached"
        )

        with self.assertRaises(EventRegistrationError) as raised:
            await service.register(event_id=17, user_id=42)

        self.assertEqual(raised.exception.code, "capacity_reached")

    async def test_concurrent_duplicate_application_returns_existing_status(self) -> None:
        service, _events, participation, _notifications = self.service(
            event(policy="limited")
        )
        participation.apply_individual.side_effect = ParticipationError(  # type: ignore[attr-defined]
            "application already exists"
        )
        participation.repository.list_user_applications.side_effect = [  # type: ignore[attr-defined]
            [],
            [application("waitlisted")],
        ]

        result = await service.register(event_id=17, user_id=42)

        self.assertEqual(result.outcome, "application_waitlisted")

    async def test_unpublished_or_missing_event_is_unavailable(self) -> None:
        service, _events, _participation, _notifications = self.service(None)

        with self.assertRaises(EventRegistrationError) as raised:
            await service.register(event_id=17, user_id=42)

        self.assertEqual(raised.exception.code, "unavailable")

    def test_start_payload_distinguishes_opening_from_registration(self) -> None:
        self.assertEqual(_start_target_from_payload("event_17").event_id, 17)
        self.assertFalse(_start_target_from_payload("event_17").register_event)
        self.assertTrue(_start_target_from_payload("register_17").register_event)
        self.assertEqual(_start_target_from_payload("register_bad").event_id, 0)
