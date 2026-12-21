from __future__ import annotations

import sqlite3
import unittest
from contextlib import asynccontextmanager, closing

from pydantic import ValidationError

from bot.middlewares.analytics import normalize_bot_action
from community.tracking import AnalyticsEventCreate
from repositories.community.analytics import (
    _PRODUCT_EVENTS_CTE,
    PostgresAnalyticsRepository,
)


class UsageEventTests(unittest.TestCase):
    def test_aclogin_redaction_is_idempotent_for_bot_and_api(self) -> None:
        for action in (
            "aclogin:Mock-X_1",
            " ACLOGIN:@fixture ",
            "aclogin:",
            "aclogin:<redacted>",
        ):
            with self.subTest(action=action):
                self.assertEqual(normalize_bot_action(action), "aclogin:<redacted>")
                event = AnalyticsEventCreate(
                    event_name="bot_button_clicked", action=action
                )
                self.assertEqual(event.action, "aclogin:<redacted>")
        self.assertEqual(normalize_bot_action("event:open:42"), "event:open:id")
        for field in ({"action": "open:<x>"}, {"source": "aclogin:<redacted>"}):
            with self.assertRaises(ValidationError):
                AnalyticsEventCreate(event_name="event_opened", **field)

    def test_product_counts_exclude_telemetry_by_event_name_not_action(self) -> None:
        # Exercise the production SQL projection with no external service.
        with closing(sqlite3.connect(":memory:")) as db:
            db.executescript(
                """
                CREATE TABLE analytics_events
                    (community_id, user_id, occurred_at, surface, event_name, action);
                INSERT INTO analytics_events (surface, event_name, action) VALUES
                    ('mini_app', 'mini_app_web_vital', NULL),
                    ('mini_app', 'mini_app_performance', NULL),
                    ('mini_app', 'mini_app_opened', NULL),
                    ('bot', 'bot_button_clicked', 'mini_app_performance');
            """
            )
            counts = db.execute(
                f"""
                WITH {_PRODUCT_EVENTS_CTE}
                SELECT count(*), count(*) FILTER (WHERE surface = 'mini_app')
                FROM product_events
            """
            ).fetchone()
        self.assertEqual(counts, (2, 1))


class FakeAnalyticsPool:
    def __init__(self) -> None:
        self.fetchrow_queries: list[str] = []
        self.fetch_queries: list[str] = []

    @asynccontextmanager
    async def acquire(self):
        yield self

    @asynccontextmanager
    async def transaction(self, *, isolation, readonly):
        assert isolation == "repeatable_read" and readonly
        yield

    async def fetchrow(self, query: str, *_args: object) -> dict[str, object]:
        self.fetchrow_queries.append(query)
        if len(self.fetchrow_queries) == 1:
            return {
                "known_users": 10,
                "opened": 5,
                "intent": 2,
                "active_users": 5,
                "total_actions": 12,
                "bot_actions": 7,
                "mini_app_actions": 5,
                "new_users": 3,
                "planned": 1,
                "applications": 1,
                "attended": 1,
                "mentorship_requests": 0,
                "subscriptions": 2,
                "previous_active_users": 4,
                "previous_total_actions": 8,
                "previous_new_users": 2,
                "freshness_at": None,
                "bot_tracking_started_at": None,
            }
        raise AssertionError("Unexpected second totals query")

    async def fetch(self, query: str, *_args: object) -> list[dict[str, object]]:
        self.fetch_queries.append(query)
        return []


class UsageAnalyticsTests(unittest.IsolatedAsyncioTestCase):
    async def test_new_users_are_based_on_first_product_action(self) -> None:
        pool = FakeAnalyticsPool()

        dashboard = await PostgresAnalyticsRepository(pool).usage_dashboard(  # type: ignore[arg-type]
            community_id=1,
            days=30,
        )

        self.assertEqual(dashboard.totals.new_users, 3)
        totals_query = pool.fetchrow_queries[0]
        daily_query = pool.fetch_queries[0]
        self.assertIn("first_actions AS", totals_query)
        self.assertIn("min(occurred_at) AS first_seen_at", totals_query)
        self.assertNotIn("timestamp >= $2", totals_query)
        self.assertIn("user_first_actions AS", daily_query)
        self.assertIn("first_seen_at AT TIME ZONE", daily_query)


if __name__ == "__main__":
    unittest.main()
