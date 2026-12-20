from __future__ import annotations

import unittest
from datetime import UTC, datetime
from unittest.mock import AsyncMock

from repositories.broadcasts import BroadcastRecord, BroadcastRepositoryPostgres
from repositories.broadcasts.postgres import SERIES_MEMBERS_AUDIENCE
from repositories.users.postgres import UserRepositoryPostgres
from services.broadcasts import BroadcastService, build_web_app_delivery


class AsyncContext:
    def __init__(self, value: object) -> None:
        self.value = value

    async def __aenter__(self) -> object:
        return self.value

    async def __aexit__(self, *_args: object) -> None:
        return None


class ExplicitQueueConnection:
    def __init__(self) -> None:
        self.fetchval_queries: list[str] = []
        self.execute_queries: list[str] = []

    def transaction(self) -> AsyncContext:
        return AsyncContext(self)

    async def fetch(self, _query: str, *_args: object) -> list[dict[str, int]]:
        return [{"user_id": 42}]

    async def fetchval(self, query: str, *_args: object) -> bool:
        self.fetchval_queries.append(query)
        return True

    async def executemany(self, _query: str, _args: object) -> None:
        return None

    async def execute(self, query: str, *_args: object) -> str:
        self.execute_queries.append(query)
        return "INSERT 0 1"


class ExplicitQueuePool:
    def __init__(self, connection: ExplicitQueueConnection) -> None:
        self.connection = connection

    def acquire(self) -> AsyncContext:
        return AsyncContext(self.connection)


class EventRegistrantBroadcastTests(unittest.IsolatedAsyncioTestCase):
    async def test_event_broadcast_history_is_scoped_by_preview_event(self) -> None:
        pool = AsyncMock()
        pool.fetch.return_value = []
        repository = BroadcastRepositoryPostgres(pool)

        result = await repository.list_recent_for_event(5)

        self.assertEqual(result, [])
        query = pool.fetch.await_args.args[0]
        self.assertIn("JOIN broadcast_previews AS preview", query)
        self.assertIn("preview.filters ->> 'event_id'", query)
        self.assertEqual(pool.fetch.await_args.args[1:], ("5", 50))

    async def test_broadcast_scope_is_restored_from_consumed_preview(self) -> None:
        pool = AsyncMock()
        pool.fetchrow.return_value = {
            "audience": "event_registrants",
            "filters": '{"event_id": 5, "occurrence_id": 6}',
        }
        repository = BroadcastRepositoryPostgres(pool)

        scope = await repository.get_broadcast_scope("admin:event:example")

        self.assertEqual(
            scope,
            (
                "event_registrants",
                {"event_id": 5, "occurrence_id": 6},
            ),
        )
        query = pool.fetchrow.await_args.args[0]
        self.assertIn("JOIN broadcast_previews AS preview", query)

    async def test_explicit_reminder_can_refresh_cancelled_payload_and_job(
        self,
    ) -> None:
        connection = ExplicitQueueConnection()
        repository = BroadcastRepositoryPostgres(  # type: ignore[arg-type]
            ExplicitQueuePool(connection)
        )

        created = await repository.enqueue_explicit(
            broadcast_id="community:reminder:6:42:60",
            actor_id=1,
            user_ids=[42],
            message="Начало: 09.09.2026 18:00",
            run_at=datetime(2026, 9, 9, 14, 0, tzinfo=UTC),
        )

        self.assertTrue(created)
        broadcast_query = connection.fetchval_queries[0]
        self.assertIn("ON CONFLICT (id) DO UPDATE", broadcast_query)
        self.assertIn("status = 'queued'", broadcast_query)
        self.assertIn("WHERE broadcasts.status IN ('queued', 'cancelled')", broadcast_query)
        job_query = connection.execute_queries[0]
        self.assertIn("ON CONFLICT (id) DO UPDATE", job_query)
        self.assertIn("status = 'pending'", job_query)

    async def test_coworking_audience_includes_legacy_subscribers_without_new_consent(
        self,
    ) -> None:
        pool = AsyncMock()
        pool.fetch.return_value = [{"id": 1}, {"id": 2}]
        repository = UserRepositoryPostgres(pool)

        recipients = await repository.get_broadcast_users("coworking")

        self.assertEqual(recipients, [1, 2])
        query = pool.fetch.await_args.args[0]
        self.assertIn("subscription.coworking = TRUE", query)
        self.assertIn("OR NOT EXISTS", query)
        self.assertEqual(pool.fetch.await_args.args[1], False)

    async def test_coworking_preview_counts_all_subscribers(self) -> None:
        connection = AsyncMock()
        connection.fetchval.return_value = 168

        count = await BroadcastRepositoryPostgres._recipient_count(
            connection,
            "coworking",
        )

        self.assertEqual(count, 168)
        query = connection.fetchval.await_args.args[0]
        self.assertIn("subscription.coworking = TRUE", query)
        self.assertIn("OR NOT EXISTS", query)

    async def test_broad_audience_excludes_alumni_unless_explicitly_included(
        self,
    ) -> None:
        connection = AsyncMock()
        connection.fetchval.return_value = 12

        count = await BroadcastRepositoryPostgres._recipient_count(
            connection,
            "all",
            {"alumni_relevant": False},
        )

        self.assertEqual(count, 12)
        query = connection.fetchval.await_args.args[0]
        self.assertIn("profiles AS profile", query)
        self.assertIn("profile.is_alumni", query)
        self.assertEqual(connection.fetchval.await_args.args[1], False)

        await BroadcastRepositoryPostgres._recipient_count(
            connection,
            "itam_digest",
            {"alumni_relevant": True},
        )
        query = connection.fetchval.await_args.args[0]
        self.assertIn("subscription.itam_digest = TRUE", query)
        self.assertEqual(connection.fetchval.await_args.args[1], True)

    def test_mini_app_anchor_becomes_native_web_app_button(self) -> None:
        message, markup = build_web_app_delivery(
            (
                "⚠️ <b>Мероприятие перенесено</b>\n\n"
                '<a href="https://itatmisis.ru/community/app-v2/?event=7&amp;source=broadcast">'
                "Открыть актуальную карточку</a>"
            ),
            "https://itatmisis.ru/community/app-v2/",
        )

        self.assertEqual(message, "⚠️ <b>Мероприятие перенесено</b>")
        self.assertIsNotNone(markup)
        assert markup is not None
        button = markup.inline_keyboard[0][0]
        self.assertEqual(button.text, "Открыть актуальную карточку")
        self.assertIsNotNone(button.web_app)
        assert button.web_app is not None
        self.assertEqual(
            button.web_app.url,
            "https://itatmisis.ru/community/app-v2/?event=7&source=broadcast",
        )

    def test_legacy_app_route_is_also_moved_to_web_app_button(self) -> None:
        message, markup = build_web_app_delivery(
            '<a href="https://itatmisis.ru/community/app/?event=7">Открыть событие</a>',
            "https://itatmisis.ru/community/app-v2/",
        )

        self.assertEqual(message, "Открыть событие")
        self.assertIsNotNone(markup)

    def test_external_anchor_remains_a_regular_link(self) -> None:
        original = '<a href="https://info.itatmisis.ru/clubs">Клубы</a>'
        message, markup = build_web_app_delivery(
            original,
            "https://itatmisis.ru/community/app-v2/",
        )

        self.assertEqual(message, original)
        self.assertIsNone(markup)

    def test_preview_hash_detects_same_size_recipient_substitution(self) -> None:
        filters = '{"event_id": 7, "occurrence_id": 11}'
        original = BroadcastRepositoryPostgres._preview_hash(
            "event_registrants", filters, [2, 3]
        )
        changed = BroadcastRepositoryPostgres._preview_hash(
            "event_registrants", filters, [2, 4]
        )

        self.assertNotEqual(original, changed)

    async def test_recipient_query_excludes_withdrawn_and_course_only_users(
        self,
    ) -> None:
        connection = AsyncMock()
        connection.fetch.return_value = [
            {"user_id": 2},
            {"user_id": 3},
            {"user_id": 5},
        ]

        recipients = await BroadcastRepositoryPostgres._recipient_ids(
            connection,
            "event_registrants",
            {"event_id": 7, "occurrence_id": 11},
        )

        self.assertEqual(recipients, [2, 3, 5])
        query = connection.fetch.await_args.args[0]
        self.assertIn("event_plans", query)
        self.assertIn("event_applications", query)
        self.assertIn("event_team_members", query)
        self.assertIn("'submitted', 'approved', 'waitlisted'", query)
        self.assertIn("personal_data_consents", query)
        self.assertNotIn("content_subscriptions", query)
        self.assertEqual(connection.fetch.await_args.args[1:3], (7, 11))

    async def test_course_audience_combines_subscribers_plans_and_applicants(
        self,
    ) -> None:
        connection = AsyncMock()
        connection.fetch.return_value = [
            {"user_id": 2},
            {"user_id": 4},
            {"user_id": 9},
        ]

        recipients = await BroadcastRepositoryPostgres._recipient_ids(
            connection,
            SERIES_MEMBERS_AUDIENCE,
            {"series_id": 17},
        )

        self.assertEqual(recipients, [2, 4, 9])
        query = connection.fetch.await_args.args[0]
        self.assertIn("content_subscriptions", query)
        self.assertIn("event_plans", query)
        self.assertIn("event_applications", query)
        self.assertIn("event_team_members", query)
        self.assertIn("notifications_enabled", query)
        self.assertIn("reminder_enabled", query)
        self.assertIn("personal_data_consents", query)
        self.assertEqual(connection.fetch.await_args.args[1], 17)

    async def test_event_registrants_use_previewed_explicit_deliveries(self) -> None:
        repository = AsyncMock()
        users = AsyncMock()
        repository.get.return_value = BroadcastRecord(
            id="event-moved",
            created_by=1,
            audience="explicit",
            message="Новое время",
            disable_notification=False,
            scheduled_at=datetime.now(UTC),
            status="queued",
        )
        repository.start.return_value = False
        service = BroadcastService(
            repository,  # type: ignore[arg-type]
            users,  # type: ignore[arg-type]
            AsyncMock(),  # type: ignore[arg-type]
            AsyncMock(),  # type: ignore[arg-type]
        )

        await service.execute("event-moved")

        users.get_broadcast_users.assert_not_awaited()
        repository.start.assert_awaited_once_with("event-moved", [])

    async def test_broad_broadcast_passes_alumni_preference_to_user_repository(
        self,
    ) -> None:
        repository = AsyncMock()
        users = AsyncMock()
        users.get_broadcast_users.return_value = []
        repository.get.return_value = BroadcastRecord(
            id="digest",
            created_by=1,
            audience="itam_digest",
            message="Новости",
            disable_notification=False,
            scheduled_at=datetime.now(UTC),
            status="queued",
            alumni_relevant=True,
        )
        repository.start.return_value = False
        service = BroadcastService(
            repository,  # type: ignore[arg-type]
            users,  # type: ignore[arg-type]
            AsyncMock(),  # type: ignore[arg-type]
            AsyncMock(),  # type: ignore[arg-type]
        )

        await service.execute("digest")

        users.get_broadcast_users.assert_awaited_once_with(
            "itam_digest", include_alumni=True
        )


if __name__ == "__main__":
    unittest.main()
