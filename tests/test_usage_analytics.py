from __future__ import annotations

import unittest

from repositories.community.analytics import PostgresAnalyticsRepository


class FakeAnalyticsPool:
    def __init__(self) -> None:
        self.fetchrow_queries: list[str] = []
        self.fetch_queries: list[str] = []

    async def fetchrow(self, query: str, *_args: object) -> dict[str, object]:
        self.fetchrow_queries.append(query)
        if len(self.fetchrow_queries) == 1:
            return {
                "known_users": 10,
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
        return {"known": 10, "opened": 5, "intent": 2, "attended": 1}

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
