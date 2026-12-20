from __future__ import annotations

import unittest
from datetime import datetime
from unittest.mock import AsyncMock

from fastapi import HTTPException
from pydantic import ValidationError

from community.access import ResourceScope, has_permission
from community.models import AuthenticatedUser, RoleAssignment
from community.roles import RoleGrant
from repositories.coworking.models import CoworkingStatus
from repositories.community.roles import PostgresRoleRepository
from web.routes.admin_coworking import (
    CoworkingStatusChange,
    change_coworking_status,
)


def coworking_manager() -> AuthenticatedUser:
    return AuthenticatedUser(
        id=42,
        first_name="Ada",
        username="ada",
        roles=[
            RoleAssignment(
                role="coworking_manager",
                scope_type="community",
                scope_id=1,
            )
        ],
    )


class CoworkingAccessTests(unittest.TestCase):
    def test_coworking_manager_has_only_scoped_coworking_permission(self) -> None:
        user = coworking_manager()

        self.assertTrue(
            has_permission(user, "coworking.manage", ResourceScope(community_id=1))
        )
        self.assertFalse(
            has_permission(user, "broadcasts.manage", ResourceScope(community_id=1))
        )
        self.assertFalse(
            has_permission(user, "coworking.manage", ResourceScope(community_id=2))
        )

    def test_coworking_role_cannot_be_granted_at_another_scope(self) -> None:
        with self.assertRaises(ValidationError):
            RoleGrant(
                user_id=42,
                role="coworking_manager",
                scope_type="platform",
                scope_id=None,
            )


class CoworkingWebMutationTests(unittest.IsolatedAsyncioTestCase):
    async def test_unconfirmed_change_never_touches_operation_or_service(self) -> None:
        service = AsyncMock()
        operations = AsyncMock()

        with self.assertRaises(HTTPException) as context:
            await change_coworking_status(
                CoworkingStatusChange(action="open", confirmed=False),
                coworking_manager(),
                service,
                operations,
                "test-key-123",
            )

        self.assertEqual(context.exception.status_code, 409)
        operations.reserve.assert_not_awaited()
        service.open.assert_not_awaited()

    async def test_open_uses_prevalidated_workflow_without_direct_delivery(self) -> None:
        service = AsyncMock()
        operations = AsyncMock()
        operations.reserve.return_value = "new"
        changed_at = datetime(2026, 8, 9, 12, 0)
        service.get_status.side_effect = [
            CoworkingStatus("@old", "close", None, changed_at, 7, "Old", "old"),
            CoworkingStatus("@ada", "open", None, changed_at, 42, "Ada", "ada"),
        ]
        service.get_subscriber_count.return_value = 17
        service.scheduler.get_jobs.return_value = {}

        result = await change_coworking_status(
            CoworkingStatusChange(action="open", confirmed=True),
            coworking_manager(),
            service,
            operations,
            "test-key-456",
        )

        self.assertEqual(result.status, "open")
        self.assertEqual(result.subscriber_count, 17)
        service.open.assert_awaited_once()
        self.assertTrue(service.open.await_args.kwargs["permission_prevalidated"])
        operations.complete.assert_awaited_once_with("test-key-456")

    async def test_completed_idempotency_key_does_not_repeat_change(self) -> None:
        service = AsyncMock()
        operations = AsyncMock()
        operations.reserve.return_value = "completed"
        service.get_status.return_value = CoworkingStatus(
            "@ada", "close", None, datetime(2026, 8, 9, 12, 0), 42, "Ada", "ada"
        )
        service.get_subscriber_count.return_value = 17

        result = await change_coworking_status(
            CoworkingStatusChange(action="close", duration_minutes=-1, confirmed=True),
            coworking_manager(),
            service,
            operations,
            "test-key-789",
        )

        self.assertTrue(result.replayed)
        service.close.assert_not_awaited()
        operations.complete.assert_not_awaited()


class TeamDirectoryTests(unittest.IsolatedAsyncioTestCase):
    async def test_blank_search_lists_existing_bot_admins_with_legacy_rights(self) -> None:
        pool = AsyncMock()
        pool.fetch.side_effect = [
            [
                {
                    "id": 42,
                    "display_name": "Ada Lovelace",
                    "username": "ada",
                    "educational_group": None,
                    "is_bot_admin": True,
                }
            ],
            [],
            [{"user_id": 42, "name": "coworking"}],
        ]
        repository = PostgresRoleRepository(pool)

        users = await repository.search_users("")

        self.assertEqual(len(users), 1)
        self.assertTrue(users[0].is_bot_admin)
        self.assertEqual(users[0].legacy_rights, ["coworking"])
        first_query = pool.fetch.await_args_list[0]
        self.assertIn("tg.is_admin = TRUE", first_query.args[0])
        self.assertEqual(first_query.args[2], 100)


if __name__ == "__main__":
    unittest.main()
