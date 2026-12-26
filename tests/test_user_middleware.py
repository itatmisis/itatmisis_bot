import unittest

from aiogram import types

from bot.middlewares.user import UserMiddleware, _private_contact


class FakeUserRepository:
    def __init__(self) -> None:
        self.saved_users: list[tuple[int, str, str | None, str | None, bool, str]] = []

    async def save_user(
        self,
        tg_id: int,
        first_name: str,
        last_name: str | None,
        username: str | None,
        is_premium: bool = False,
        language_code: str = "ru",
        *,
        private_contact: bool = False,
    ) -> None:
        self.private_contact = private_contact
        self.saved_users.append(
            (tg_id, first_name, last_name, username, is_premium, language_code)
        )

    async def get_user(self, tg_id: int, with_profile: bool) -> dict[str, object]:
        return {"tg_id": tg_id, "with_profile": with_profile}


class UserMiddlewareTests(unittest.IsolatedAsyncioTestCase):
    async def test_user_is_saved_and_injected_before_handler(self) -> None:
        repository = FakeUserRepository()
        middleware = UserMiddleware(repository)  # type: ignore[arg-type]
        event = types.Update(update_id=1)
        user = types.User(
            id=42,
            is_bot=False,
            first_name="Ada",
            last_name="Lovelace",
            username="ada",
            is_premium=True,
            language_code="en-US",
        )
        data: dict[str, object] = {"event_from_user": user}

        async def handler(
            received_event: types.TelegramObject,
            received_data: dict[str, object],
        ) -> str:
            self.assertIs(received_event, event)
            self.assertIs(received_data["user_repo"], repository)
            self.assertEqual(
                received_data["tg_user"],
                {"tg_id": 42, "with_profile": True},
            )
            return "handled"

        result = await middleware(handler, event, data)  # type: ignore[arg-type]

        self.assertEqual(result, "handled")
        self.assertFalse(repository.private_contact)
        self.assertEqual(
            repository.saved_users,
            [(42, "Ada", "Lovelace", "ada", True, "en")],
        )

    def test_only_own_private_chat_is_a_contact(self) -> None:
        for kind, chat_id, expected in (("private", 42, True), ("group", -42, False), ("private", 7, False)):
            message = types.Message(message_id=1, date=1, chat=types.Chat(id=chat_id, type=kind))
            self.assertEqual(_private_contact(types.Update(update_id=3, message=message), 42), expected)

    async def test_event_without_user_passes_through(self) -> None:
        repository = FakeUserRepository()
        middleware = UserMiddleware(repository)  # type: ignore[arg-type]
        event = types.Update(update_id=2)
        data: dict[str, object] = {}

        async def handler(
            received_event: types.TelegramObject,
            received_data: dict[str, object],
        ) -> str:
            self.assertIs(received_event, event)
            self.assertNotIn("user_repo", received_data)
            self.assertNotIn("tg_user", received_data)
            return "passed-through"

        result = await middleware(handler, event, data)  # type: ignore[arg-type]

        self.assertEqual(result, "passed-through")
        self.assertEqual(repository.saved_users, [])


if __name__ == "__main__":
    unittest.main()
