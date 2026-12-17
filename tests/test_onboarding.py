from __future__ import annotations

import unittest
from datetime import UTC, datetime, timedelta

from repositories.community.onboarding import PostgresOnboardingRepository
from scripts.migrate import MIGRATIONS_DIR


def progress_row(**overrides: object) -> dict[str, object]:
    starts_at = datetime.now(UTC) - timedelta(hours=1)
    values: dict[str, object] = {
        "id": 1,
        "slug": "first-day-2026",
        "title": "Первый день в ITAM",
        "description": "Познакомься с ITAM",
        "reward_title": "Набор стикеров ITAM",
        "starts_at": starts_at,
        "ends_at": starts_at + timedelta(days=1),
        "status": "active",
        "enrolled_at": starts_at,
        "completed_at": None,
        "reward_issued_at": None,
        "require_profile_completed": True,
        "required_club_subscriptions": 1,
        "required_article_views": 2,
        "required_event_plans": 1,
        "required_stand_checkins": 3,
        "profile_completed": 1,
        "club_subscriptions": 1,
        "article_views": 2,
        "event_plans": 1,
        "stand_checkins": 2,
    }
    values.update(overrides)
    return values


class OnboardingProgressTests(unittest.TestCase):
    def test_route_completes_only_after_three_distinct_stands(self) -> None:
        incomplete = PostgresOnboardingRepository._progress_from_row(
            progress_row(),  # type: ignore[arg-type]
            stands=[],
        )
        complete = PostgresOnboardingRepository._progress_from_row(
            progress_row(stand_checkins=3),  # type: ignore[arg-type]
            stands=[],
        )

        self.assertFalse(incomplete.completed)
        self.assertEqual(incomplete.completed_tasks, 4)
        self.assertTrue(complete.completed)
        self.assertEqual(complete.completed_tasks, 5)

    def test_disabled_optional_task_is_not_shown_or_counted(self) -> None:
        result = PostgresOnboardingRepository._progress_from_row(
            progress_row(required_event_plans=0, event_plans=0),  # type: ignore[arg-type]
            stands=[],
        )

        self.assertNotIn("event_plans", {task.id for task in result.tasks})
        self.assertEqual(result.total_tasks, 4)

    def test_stand_task_title_uses_configured_requirement(self) -> None:
        result = PostgresOnboardingRepository._progress_from_row(
            progress_row(required_stand_checkins=2),  # type: ignore[arg-type]
            stands=[],
        )

        stand_task = next(task for task in result.tasks if task.id == "stand_checkins")
        self.assertEqual(stand_task.title, "Познакомься с 2 клубами")

    def test_migration_is_additive_and_seeds_tomorrow_route(self) -> None:
        sql = (MIGRATIONS_DIR / "0029_first_day_onboarding.sql").read_text(
            encoding="utf-8"
        ).lower()

        for table in (
            "onboarding_challenges",
            "onboarding_participants",
            "onboarding_article_views",
            "onboarding_challenge_stands",
        ):
            self.assertIn(f"create table if not exists {table}", sql)
        self.assertIn("first-day-2026", sql)
        self.assertIn("required_stand_checkins", sql)
        self.assertNotIn("drop table", sql)


class OnboardingVisibilityTests(unittest.IsolatedAsyncioTestCase):
    async def test_user_progress_only_reads_current_active_route(self) -> None:
        class RecordingPool:
            query = ""

            async def fetchrow(self, query: str, *_args: object) -> None:
                self.query = query
                return None

        pool = RecordingPool()
        repository = PostgresOnboardingRepository(pool)  # type: ignore[arg-type]

        result = await repository.get_progress(
            user_id=1,
            auto_enroll=False,
        )

        self.assertIsNone(result)
        normalized_query = " ".join(pool.query.split()).lower()
        self.assertIn("challenge.status = 'active'", normalized_query)
        self.assertIn("current_timestamp >= challenge.starts_at", normalized_query)
        self.assertIn("current_timestamp < challenge.ends_at", normalized_query)


if __name__ == "__main__":
    unittest.main()
