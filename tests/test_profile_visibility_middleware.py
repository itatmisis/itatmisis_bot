from __future__ import annotations

import unittest
from datetime import datetime, timezone
from unittest.mock import AsyncMock, patch

from aiogram import types

from bot.middlewares.profile_visibility import ProfileVisibilityGateMiddleware


def private_update(text: str) -> types.Update:
    user = types.User(id=42, is_bot=False, first_name="Ada")
    return types.Update(
        update_id=1,
        message=types.Message(
            message_id=1,
            date=datetime.now(timezone.utc),
            chat=types.Chat(id=42, type="private"),
            from_user=user,
            text=text,
        ),
    )


class ProfileVisibilityGateMiddlewareTests(unittest.IsolatedAsyncioTestCase):
    async def test_undecided_user_cannot_bypass_gate_with_another_command(self) -> None:
        repository = AsyncMock()
        repository.visibility_decided.return_value = False
        middleware = ProfileVisibilityGateMiddleware(repository)
        update = private_update("/help")
        handler = AsyncMock(return_value="handled")

        with (
            patch.object(types.Message, "answer", new=AsyncMock()) as answer,
            patch(
                "bot.middlewares.profile_visibility._", side_effect=lambda value: value
            ),
            patch(
                "bot.middlewares.profile_visibility.profile_visibility_keyboard",
                return_value=None,
            ),
        ):
            result = await middleware(
                handler,
                update,
                {"event_from_user": update.message.from_user},
            )

        self.assertIsNone(result)
        handler.assert_not_awaited()
        answer.assert_awaited_once()

    async def test_decided_user_continues_to_requested_handler(self) -> None:
        repository = AsyncMock()
        repository.visibility_decided.return_value = True
        middleware = ProfileVisibilityGateMiddleware(repository)
        update = private_update("/help")
        handler = AsyncMock(return_value="handled")

        result = await middleware(
            handler,
            update,
            {"event_from_user": update.message.from_user},
        )

        self.assertEqual(result, "handled")
        handler.assert_awaited_once()

    async def test_start_reaches_handler_to_keep_deep_link_context(self) -> None:
        repository = AsyncMock()
        middleware = ProfileVisibilityGateMiddleware(repository)
        update = private_update("/start event_17")
        handler = AsyncMock(return_value="start")

        result = await middleware(
            handler,
            update,
            {"event_from_user": update.message.from_user},
        )

        self.assertEqual(result, "start")
        repository.visibility_decided.assert_not_awaited()


if __name__ == "__main__":
    unittest.main()
