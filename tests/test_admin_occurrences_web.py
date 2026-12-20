from __future__ import annotations

import unittest
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from community.events import OccurrenceUpdate, OccurrenceView
from web.routes.admin_occurrences import update_occurrence


class AdminOccurrenceRouteTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        starts_at = datetime(2026, 9, 4, 16, 0, tzinfo=UTC)
        self.result = OccurrenceView(
            id=42,
            starts_at=starts_at,
            ends_at=starts_at + timedelta(hours=2),
            place_name="Аудитория 101",
            place_details="",
            status="moved",
            change_note="Мероприятие перенесено организатором",
        )
        self.repository = SimpleNamespace(
            get_occurrence_scope=AsyncMock(return_value=(1, 7, None, None, None))
        )
        self.service = SimpleNamespace(
            repository=self.repository,
            update_occurrence=AsyncMock(return_value=self.result),
        )
        self.notifications = SimpleNamespace(
            notify_occurrence_changed=AsyncMock(),
            reschedule_occurrence_reminders=AsyncMock(),
        )
        self.user = SimpleNamespace(id=99)
        self.payload = OccurrenceUpdate(
            starts_at=starts_at,
            ends_at=starts_at + timedelta(hours=2),
            status="moved",
        )

    async def test_move_can_be_saved_without_automatic_notification(self) -> None:
        with patch("web.routes.admin_occurrences.has_permission", return_value=True):
            result = await update_occurrence(
                occurrence_id=42,
                payload=self.payload,
                user=self.user,
                service=self.service,
                notifications=self.notifications,
                notify_subscribers=False,
            )

        self.assertEqual(result, self.result)
        self.notifications.notify_occurrence_changed.assert_not_awaited()
        self.notifications.reschedule_occurrence_reminders.assert_awaited_once_with(
            42,
            actor_id=99,
        )

    async def test_existing_subscriber_notification_remains_the_default(self) -> None:
        with patch("web.routes.admin_occurrences.has_permission", return_value=True):
            await update_occurrence(
                occurrence_id=42,
                payload=self.payload,
                user=self.user,
                service=self.service,
                notifications=self.notifications,
                notify_subscribers=True,
            )

        self.notifications.notify_occurrence_changed.assert_awaited_once_with(
            42,
            actor_id=99,
        )
        self.notifications.reschedule_occurrence_reminders.assert_not_awaited()


if __name__ == "__main__":
    unittest.main()
