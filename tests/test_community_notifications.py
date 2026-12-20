from __future__ import annotations

import unittest
from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock

from community.notifications import (
    CommunityNotificationService,
    NotificationOccurrence,
)


class FakeNotificationRepository:
    def __init__(self, occurrence: NotificationOccurrence) -> None:
        self.occurrence = occurrence
        self.recipients = [10, 20]

    async def get_occurrence(self, occurrence_id: int) -> NotificationOccurrence | None:
        return self.occurrence if occurrence_id == self.occurrence.id else None

    async def get_occurrence_recipients(
        self,
        occurrence_id: int,
        *,
        include_hidden: bool = False,
    ) -> list[int]:
        return self.recipients

    async def get_series_occurrences(
        self,
        series_id: int,
        *,
        include_hidden: bool = False,
    ) -> list[int]:
        return [self.occurrence.id] if series_id == self.occurrence.series_id else []

    async def get_event_occurrences(
        self,
        event_id: int,
        *,
        include_hidden: bool = False,
    ) -> list[int]:
        return [self.occurrence.id] if event_id == self.occurrence.event_id else []

    async def get_application_recipients(self, application_id: int) -> list[int]:
        return [10]

    async def get_event_title(self, event_id: int) -> str | None:
        return self.occurrence.title if event_id == self.occurrence.event_id else None


class FakeNotificationQueue:
    def __init__(self) -> None:
        self.enqueued: list[dict[str, object]] = []
        self.cancelled: list[str] = []

    async def enqueue(self, **values: object) -> bool:
        self.enqueued.append(values)
        return True

    async def cancel(self, broadcast_id: str) -> bool:
        self.cancelled.append(broadcast_id)
        return True


class CommunityNotificationTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        self.now = datetime(2026, 9, 1, 10, 0, tzinfo=UTC)
        self.occurrence = NotificationOccurrence(
            id=5,
            event_id=7,
            series_id=3,
            title="Python & практика",
            starts_at=self.now + timedelta(days=2),
            place_name="Аудитория 101",
            status="scheduled",
            updated_at=self.now,
        )
        self.repository = FakeNotificationRepository(self.occurrence)
        self.queue = FakeNotificationQueue()
        self.service = CommunityNotificationService(
            self.repository,
            self.queue,
            "https://community.example/app",
        )

    async def test_plan_schedules_two_durable_reminders(self) -> None:
        await self.service.schedule_user_reminders(5, 10, now=self.now)

        self.assertEqual(len(self.queue.enqueued), 2)
        self.assertEqual(
            {item["broadcast_id"] for item in self.queue.enqueued},
            {"community:reminder:5:10:1440", "community:reminder:5:10:60"},
        )
        self.assertIn("Python &amp; практика", str(self.queue.enqueued[0]["message"]))
        self.assertIn(
            "Начало: 03.09.2026 13:00", str(self.queue.enqueued[0]["message"])
        )
        self.assertIn("source=broadcast", str(self.queue.enqueued[0]["message"]))
        self.assertIn(
            "https://community.example/app/?event=7",
            str(self.queue.enqueued[0]["message"]),
        )
        self.assertIn(
            "delivery=community%3Areminder%3A5%3A10",
            str(self.queue.enqueued[0]["message"]),
        )
        self.assertEqual(
            {item["run_at"] for item in self.queue.enqueued},
            {
                self.occurrence.starts_at - timedelta(hours=24),
                self.occurrence.starts_at - timedelta(hours=1),
            },
        )

    async def test_unplan_cancels_every_pending_reminder(self) -> None:
        await self.service.cancel_user_reminders(5, 10)

        self.assertEqual(
            self.queue.cancelled,
            ["community:reminder:5:10:1440", "community:reminder:5:10:60"],
        )

    async def test_hiding_event_cancels_all_pending_reminders(self) -> None:
        await self.service.cancel_event_reminders(7)

        self.assertEqual(
            self.queue.cancelled,
            [
                "community:reminder:5:10:1440",
                "community:reminder:5:10:60",
                "community:reminder:5:20:1440",
                "community:reminder:5:20:60",
            ],
        )

    async def test_occurrence_change_notifies_all_and_reschedules(self) -> None:
        self.occurrence.starts_at = self.now + timedelta(days=3)
        self.occurrence.status = "moved"
        self.occurrence.change_note = "Перенесли на пятницу"
        self.occurrence.updated_at = self.now + timedelta(seconds=1)

        await self.service.notify_occurrence_changed(5, actor_id=99, now=self.now)

        change = self.queue.enqueued[0]
        self.assertEqual(change["user_ids"], [10, 20])
        self.assertIn("Перенесли на пятницу", str(change["message"]))
        self.assertIn("04.09.2026 13:00", str(change["message"]))
        self.assertIn("content=occurrence_change", str(change["message"]))
        self.assertIn(
            "delivery=community%3Aoccurrence-change%3A5", str(change["message"])
        )
        self.assertEqual(len(self.queue.cancelled), 4)
        self.assertEqual(len(self.queue.enqueued), 5)

    async def test_silent_reschedule_moves_reminders_without_change_message(
        self,
    ) -> None:
        self.occurrence.starts_at = self.now + timedelta(days=3)
        self.occurrence.status = "moved"

        await self.service.reschedule_occurrence_reminders(
            5,
            actor_id=99,
            now=self.now,
        )

        self.assertEqual(len(self.queue.cancelled), 4)
        self.assertEqual(len(self.queue.enqueued), 4)
        self.assertTrue(
            all(
                str(item["broadcast_id"]).startswith("community:reminder:5:")
                for item in self.queue.enqueued
            )
        )

    async def test_rejection_notification_uses_custom_message_safely(self) -> None:
        await self.service.notify_application_status(
            31,
            7,
            "rejected",
            actor_id=99,
            decision_message="Привет!\nПопробуй ещё раз <позже>",
            now=self.now,
        )

        message = str(self.queue.enqueued[0]["message"])
        self.assertIn("Привет!\nПопробуй ещё раз &lt;позже&gt;", message)
        self.assertIn("Открыть событие", message)
        self.assertNotIn("<позже>", message)



    async def test_sync_and_schedule_event_reminders_avoid_n_plus_one_queries(
        self,
    ) -> None:
        self.repository.recipients = list(range(1, 21))
        occ_calls = 0
        rec_calls = 0
        orig_get_occ = self.repository.get_occurrence
        orig_get_rec = self.repository.get_occurrence_recipients

        async def counted_get_occ(occurrence_id: int):
            nonlocal occ_calls
            occ_calls += 1
            return await orig_get_occ(occurrence_id)

        async def counted_get_rec(occurrence_id: int, *, include_hidden: bool = False):
            nonlocal rec_calls
            rec_calls += 1
            return await orig_get_rec(occurrence_id, include_hidden=include_hidden)

        self.repository.get_occurrence = counted_get_occ  # type: ignore[method-assign]
        self.repository.get_occurrence_recipients = counted_get_rec  # type: ignore[method-assign]

        await self.service.sync_event_reminders(7, list(range(1, 21)), actor_id=99)
        self.assertEqual(occ_calls, 1)
        self.assertEqual(rec_calls, 1)

        occ_calls = 0
        rec_calls = 0
        await self.service.schedule_event_reminders(7, actor_id=99)
        self.assertEqual(occ_calls, 1)
        self.assertEqual(rec_calls, 1)

    async def test_notify_and_reschedule_occurrence_reminders_avoid_n_plus_one(
        self,
    ) -> None:
        self.repository.recipients = list(range(1, 21))
        get_occurrence = AsyncMock(wraps=self.repository.get_occurrence)
        self.repository.get_occurrence = get_occurrence  # type: ignore[method-assign]

        await self.service.notify_occurrence_changed(5, actor_id=99, now=self.now)
        self.assertEqual(get_occurrence.await_count, 1)

        get_occurrence.reset_mock()
        await self.service.reschedule_occurrence_reminders(5, actor_id=99, now=self.now)
        self.assertEqual(get_occurrence.await_count, 1)


if __name__ == "__main__":
    unittest.main()
