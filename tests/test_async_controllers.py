import unittest
from unittest.mock import AsyncMock

from controllers.club import ClubController
from controllers.coworking import CoworkingController
from repositories.club.models import ClubInfo
from repositories.users.models import AdminRights, TelegramUser


def telegram_user(*, is_admin: bool, rights: tuple[str, ...] = ()) -> TelegramUser:
    return TelegramUser(
        tg_id=42,
        first_name="Ada",
        last_name="Lovelace",
        username="ada",
        is_premium=False,
        language_code="en",
        is_admin=is_admin,
        admin_rights=AdminRights(
            right_model={index: right for index, right in enumerate(rights, start=1)}
        ),
    )


class AsyncControllerTests(unittest.IsolatedAsyncioTestCase):
    async def test_admin_can_change_coworking_status(self) -> None:
        users = AsyncMock()
        coworking = AsyncMock()
        users.get_user.return_value = telegram_user(
            is_admin=True, rights=("coworking",)
        )
        controller = CoworkingController(coworking, users)

        result = await controller.set_status(42, "open")

        coworking.set_status.assert_awaited_once_with(42, "open", None)
        self.assertEqual(result.status, "open")
        self.assertEqual(result.responsible_mention, "@ada")

    async def test_non_admin_cannot_change_coworking_status(self) -> None:
        users = AsyncMock()
        coworking = AsyncMock()
        users.get_user.return_value = telegram_user(is_admin=False)
        controller = CoworkingController(coworking, users)

        with self.assertRaises(PermissionError):
            await controller.set_status(42, "open")

        coworking.set_status.assert_not_awaited()

    async def test_club_controller_awaits_repository(self) -> None:
        users = AsyncMock()
        clubs = AsyncMock()
        clubs.get_club_info.return_value = ClubInfo(
            key_name="ai_club",
            description="AI club",
            link="https://example.com",
            additional_links=[],
        )
        controller = ClubController(clubs, users)

        club = await controller.get_club_info("ai_club")

        clubs.get_club_info.assert_awaited_once_with("ai_club")
        self.assertIsNotNone(club)


if __name__ == "__main__":
    unittest.main()
