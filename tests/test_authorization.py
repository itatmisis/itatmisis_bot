import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock

from bot.keyboards.broadcast import BroadcastCallback
from repositories.subscriptions import CLUB_SUBSCRIPTION_COLUMNS
from repositories.users.models import AdminRights, TelegramUser
from services.authorization import AdminRightFilter, BroadcastAccessFilter


def user(*rights: str, is_admin: bool = True) -> TelegramUser:
    return TelegramUser(
        tg_id=42,
        first_name="Ada",
        last_name=None,
        username="ada",
        is_premium=False,
        language_code="en",
        is_admin=is_admin,
        admin_rights=AdminRights(
            right_model={index: right for index, right in enumerate(rights, start=1)}
        ),
    )


class AuthorizationTests(unittest.IsolatedAsyncioTestCase):
    def test_broadcast_cancel_callbacks_fit_telegram_limit(self) -> None:
        audiences = {"all", "coworking", *CLUB_SUBSCRIPTION_COLUMNS}
        for audience in audiences:
            packed = BroadcastCallback(
                action=f"cancel_{audience}_202608071800_deadbeef",
                auditory=audience,
            ).pack()
            self.assertLessEqual(len(packed.encode("utf-8")), 64)

    async def test_admin_right_filter_requires_global_and_scoped_right(self) -> None:
        filter_ = AdminRightFilter("coworking")

        self.assertTrue(await filter_(None, user("coworking")))
        self.assertFalse(await filter_(None, user("profiles")))
        self.assertFalse(await filter_(None, user("coworking", is_admin=False)))

    async def test_broadcast_filter_maps_audience_to_right(self) -> None:
        filter_ = BroadcastAccessFilter()

        self.assertTrue(
            await filter_(
                None,
                user("itam_broadcast"),
                callback_data=SimpleNamespace(auditory="all"),
            )
        )
        self.assertTrue(
            await filter_(
                None,
                user("acm_club"),
                callback_data=SimpleNamespace(auditory="acm_club"),
            )
        )
        self.assertFalse(
            await filter_(
                None,
                user("profiles"),
                callback_data=SimpleNamespace(auditory="all"),
            )
        )

    async def test_broadcast_filter_reads_persistent_fsm_data(self) -> None:
        state = AsyncMock()
        state.get_data.return_value = {"auditory": "coworking"}

        self.assertTrue(
            await BroadcastAccessFilter()(None, user("coworking"), state=state)
        )


if __name__ == "__main__":
    unittest.main()
