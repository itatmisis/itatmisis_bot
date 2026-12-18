from __future__ import annotations

import unittest
from datetime import UTC, datetime
from unittest.mock import AsyncMock

from fastapi import HTTPException
from pydantic import ValidationError

from community.feedback import EventFeedbackRatings, FeedbackCreate
from community.models import AuthenticatedUser, RoleAssignment
from repositories.community.feedback import PostgresFeedbackRepository
from web.routes.feedback import require_feedback_permission, router


def feedback_row(**overrides: object) -> dict[str, object]:
    now = datetime(2026, 8, 31, 18, 0, tzinfo=UTC)
    values: dict[str, object] = {
        "id": 17,
        "community_id": 1,
        "user_id": 42,
        "user_name": None,
        "username": None,
        "feedback_type": "bug_report",
        "message": "Карточка не открывается",
        "source": "mini_app_profile",
        "status": "new",
        "handled_by": None,
        "resolution_note": "",
        "created_at": now,
        "updated_at": now,
        "resolved_at": None,
    }
    values.update(overrides)
    return values


class FeedbackValidationTests(unittest.TestCase):
    def test_message_is_trimmed(self) -> None:
        payload = FeedbackCreate(
            feedback_type="feedback",
            message="  Хочу быстрый поиск  ",
        )

        self.assertEqual(payload.message, "Хочу быстрый поиск")

    def test_blank_message_is_rejected(self) -> None:
        with self.assertRaises(ValidationError):
            FeedbackCreate(feedback_type="bug_report", message="   ")

    def test_feedback_routes_are_registered(self) -> None:
        paths = {route.path for route in router.routes}

        self.assertIn("/api/v1/me/feedback", paths)
        self.assertIn("/api/v1/admin/feedback", paths)

    def test_only_privacy_managers_can_review_feedback(self) -> None:
        admin = AuthenticatedUser(
            id=7,
            first_name="Grace",
            roles=[
                RoleAssignment(
                    role="community_manager",
                    scope_type="community",
                    scope_id=1,
                )
            ],
        )
        require_feedback_permission(admin)

        with self.assertRaises(HTTPException) as raised:
            require_feedback_permission(
                AuthenticatedUser(id=42, first_name="Ada")
            )
        self.assertEqual(raised.exception.status_code, 403)


class FeedbackRepositoryTests(unittest.IsolatedAsyncioTestCase):
    async def test_create_persists_author_and_type(self) -> None:
        pool = AsyncMock()
        pool.fetchrow.return_value = feedback_row()
        repository = PostgresFeedbackRepository(pool)

        result = await repository.create(
            user_id=42,
            feedback_type="bug_report",
            message="  Карточка не открывается  ",
        )

        arguments = pool.fetchrow.await_args.args
        self.assertEqual(
            arguments[1:],
            (1, 42, "bug_report", "Карточка не открывается", None, None, None, None, None),
        )
        self.assertEqual(result.user_id, 42)
        self.assertEqual(result.feedback_type, "bug_report")
        self.assertIsNone(result.event_id)
        self.assertIsNone(result.overall_rating)

    async def test_create_stores_ten_point_recommendation(self) -> None:
        pool = AsyncMock()
        pool.fetchrow.return_value = feedback_row(
            event_id=319, feedback_type="feedback", source="mini_app_event",
            overall_rating=5, organization_rating=4, usefulness_rating=3,
            recommendation_rating=10,
        )
        repository = PostgresFeedbackRepository(pool)
        result = await repository.create(
            user_id=42, feedback_type="feedback", message="", event_id=319,
            ratings=EventFeedbackRatings(
                overall_rating=5, organization_rating=4, usefulness_rating=3,
                recommendation_rating=10,
            ),
        )
        self.assertEqual(pool.fetchrow.await_args.args[-4:], (5, 4, 3, 10))
        self.assertEqual(result.recommendation_rating, 10)

    async def test_review_records_actor_and_resolution(self) -> None:
        pool = AsyncMock()
        pool.fetchrow.return_value = feedback_row(
            user_name="Ada Lovelace",
            username="ada",
            status="resolved",
            handled_by=7,
            resolution_note="Исправлено",
        )
        repository = PostgresFeedbackRepository(pool)

        result = await repository.review(
            feedback_id=17,
            status="resolved",
            resolution_note="  Исправлено  ",
            actor_id=7,
        )

        arguments = pool.fetchrow.await_args.args
        self.assertEqual(arguments[1:], (17, 1, "resolved", "Исправлено", 7))
        self.assertIsNotNone(result)
        self.assertEqual(result.status, "resolved")  # type: ignore[union-attr]
        self.assertEqual(result.username, "ada")  # type: ignore[union-attr]


if __name__ == "__main__":
    unittest.main()
