from __future__ import annotations

import time
import unittest
from collections.abc import AsyncGenerator
from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock

from aiogram import Bot, Dispatcher
from aiogram.client.session.base import BaseSession
from aiogram.methods import TelegramMethod
from aiogram.utils.i18n import I18n

from bot.handlers import broadcast, coworking, profile
from bot.keyboards.broadcast import BroadcastCallback
from bot.keyboards.coworking_admin import CoworkingStatusCallback
from bot.keyboards.profile import ProfileMenuCallback
from bot.middlewares.locale import Localization
from repositories.coworking.models import CoworkingStatus
from repositories.users.models import AdminRights, TelegramUser


TRANSLATIONS = Path(__file__).parents[1] / "translations"


class RecordingSession(BaseSession):
    def __init__(self) -> None:
        super().__init__()
        self.methods: list[TelegramMethod[Any]] = []

    async def close(self) -> None:
        return None

    async def make_request(
        self,
        bot: Bot,
        method: TelegramMethod[Any],
        timeout: int | None = None,
    ) -> Any:
        self.methods.append(method)
        return True

    async def stream_content(
        self,
        url: str,
        headers: dict[str, Any] | None = None,
        timeout: int = 30,
        chunk_size: int = 65536,
        raise_for_status: bool = True,
    ) -> AsyncGenerator[bytes, None]:
        if False:
            yield b""


def telegram_user(user_id: int, *rights: str) -> TelegramUser:
    return TelegramUser(
        tg_id=user_id,
        first_name="Ada",
        last_name="Lovelace",
        username="ada",
        is_premium=False,
        language_code="ru",
        is_admin=bool(rights),
        admin_rights=AdminRights(
            right_model={index: right for index, right in enumerate(rights, 1)}
        ),
    )


def callback_update(update_id: int, user_id: int, data: str) -> dict[str, Any]:
    return {
        "update_id": update_id,
        "callback_query": {
            "id": f"callback-{update_id}",
            "from": {
                "id": user_id,
                "is_bot": False,
                "first_name": "Ada",
                "language_code": "ru",
            },
            "chat_instance": "e2e",
            "data": data,
            "message": {
                "message_id": update_id,
                "date": int(time.time()),
                "text": "menu",
                "chat": {"id": user_id, "type": "private"},
                "from": {
                    "id": 42,
                    "is_bot": True,
                    "first_name": "ITAM.Bot",
                },
            },
        },
    }


def message_update(update_id: int, user_id: int, text: str) -> dict[str, Any]:
    return {
        "update_id": update_id,
        "message": {
            "message_id": update_id,
            "date": int(time.time()),
            "text": text,
            "chat": {"id": user_id, "type": "private"},
            "from": {
                "id": user_id,
                "is_bot": False,
                "first_name": "Ada",
                "language_code": "ru",
            },
        },
    }


def dispatcher_with(router: Any) -> Dispatcher:
    dispatcher = Dispatcher()
    Localization(
        I18n(path=str(TRANSLATIONS), default_locale="ru", domain="messages")
    ).setup(dispatcher)
    dispatcher.include_router(router)
    return dispatcher


class BotFlowEndToEndTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self.session = RecordingSession()
        self.bot = Bot("42:TEST_TOKEN", session=self.session)

    async def asyncTearDown(self) -> None:
        await self.bot.session.close()

    async def test_profile_edit_and_save_flow(self) -> None:
        dispatcher = dispatcher_with(profile.router)
        user = telegram_user(1001)
        profile_service = AsyncMock()

        await dispatcher.feed_raw_update(
            self.bot,
            callback_update(
                1,
                user.tg_id,
                ProfileMenuCallback(action="editing", field="fio").pack(),
            ),
            tg_user=user,
            profile_service=profile_service,
        )
        await dispatcher.feed_raw_update(
            self.bot,
            message_update(2, user.tg_id, "ada lovelace"),
            tg_user=user,
            profile_service=profile_service,
        )
        await dispatcher.feed_raw_update(
            self.bot,
            callback_update(3, user.tg_id, ProfileMenuCallback(action="save").pack()),
            tg_user=user,
            profile_service=profile_service,
        )

        profile_service.save.assert_awaited_once()
        saved = profile_service.save.await_args.args[0]
        self.assertEqual(saved.profile.fio, "Ada Lovelace")
        self.assertGreaterEqual(len(self.session.methods), 5)
        await dispatcher.storage.close()

    async def test_broadcast_confirmation_enqueues_without_sending_inline(self) -> None:
        dispatcher = dispatcher_with(broadcast.router)
        user = telegram_user(1002, "itam_broadcast")
        broadcast_service = AsyncMock()
        broadcast_service.enqueue.return_value = ("all_now_request", True)

        await dispatcher.feed_raw_update(
            self.bot,
            callback_update(
                10,
                user.tg_id,
                BroadcastCallback(action="send", auditory="all").pack(),
            ),
            tg_user=user,
            broadcast_service=broadcast_service,
        )
        await dispatcher.feed_raw_update(
            self.bot,
            message_update(11, user.tg_id, "Важное объявление"),
            tg_user=user,
            broadcast_service=broadcast_service,
        )
        await dispatcher.feed_raw_update(
            self.bot,
            callback_update(
                12,
                user.tg_id,
                BroadcastCallback(action="confirm", auditory="all").pack(),
            ),
            tg_user=user,
            broadcast_service=broadcast_service,
        )

        broadcast_service.enqueue.assert_awaited_once()
        kwargs = broadcast_service.enqueue.await_args.kwargs
        self.assertEqual(kwargs["actor_id"], user.tg_id)
        self.assertEqual(kwargs["audience"], "all")
        self.assertEqual(kwargs["message"], "Важное объявление")
        await dispatcher.storage.close()

    async def test_coworking_open_flow_calls_single_use_case(self) -> None:
        dispatcher = dispatcher_with(coworking.router)
        user = telegram_user(1003, "coworking")
        coworking_service = AsyncMock()

        await dispatcher.feed_raw_update(
            self.bot,
            callback_update(
                20,
                user.tg_id,
                CoworkingStatusCallback(action=CoworkingStatus.OPEN).pack(),
            ),
            tg_user=user,
            coworking_service=coworking_service,
        )

        coworking_service.open.assert_awaited_once()
        self.assertEqual(coworking_service.open.await_args.args[0], user)
        self.assertIn("notification_message", coworking_service.open.await_args.kwargs)
        await dispatcher.storage.close()


if __name__ == "__main__":
    unittest.main()
