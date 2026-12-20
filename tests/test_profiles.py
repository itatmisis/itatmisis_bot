import json
import unittest
from unittest.mock import AsyncMock

from repositories.users.models import TelegramUser
from bot.handlers.profile_state import (
    get_profile_draft,
    save_profile_draft,
    update_profile_draft,
)
from services.profiles import (
    is_misis_email,
    normalize_educational_group,
    normalize_fio,
    parse_http_urls,
)


class FakeState:
    def __init__(self) -> None:
        self.data: dict[str, object] = {}

    async def get_data(self) -> dict[str, object]:
        return dict(self.data)

    async def update_data(self, **values: object) -> None:
        self.data.update(values)

    async def clear(self) -> None:
        self.data.clear()


def user() -> TelegramUser:
    return TelegramUser(
        tg_id=42,
        first_name="Ada",
        last_name=None,
        username="ada",
        is_premium=False,
        language_code="en",
        is_admin=False,
    )


class ProfileServiceTests(unittest.IsolatedAsyncioTestCase):
    async def test_profile_draft_is_redis_json_compatible(self) -> None:
        state = FakeState()

        draft = await update_profile_draft(
            state, user(), "skills", ["python", "postgres"]
        )

        self.assertEqual(draft.profile.skills, ["python", "postgres"])
        json.dumps(state.data)
        restored = await get_profile_draft(state, user())
        self.assertEqual(restored.profile.skills, ["python", "postgres"])

    async def test_save_profile_draft_persists_and_clears_state(self) -> None:
        state = FakeState()
        source = user()
        await update_profile_draft(state, source, "company", "ITAM")
        profile_service = AsyncMock()

        saved = await save_profile_draft(profile_service, source, state)

        self.assertEqual(saved.profile.company, "ITAM")
        profile_service.save.assert_awaited_once()
        self.assertEqual(state.data, {})

    def test_profile_validators(self) -> None:
        self.assertEqual(normalize_fio("ada lovelace"), "Ada Lovelace")
        self.assertIsNone(normalize_fio("Ada"))
        self.assertTrue(is_misis_email("ada@edu.misis.ru"))
        self.assertFalse(is_misis_email("ada@example.com"))
        self.assertEqual(normalize_educational_group("бивт-22-1"), "БИВТ-22-1")
        self.assertIsNone(normalize_educational_group("invalid"))
        self.assertEqual(
            parse_http_urls("https://example.com, http://example.org"),
            ["https://example.com", "http://example.org"],
        )
        self.assertIsNone(parse_http_urls("javascript:alert(1)"))


if __name__ == "__main__":
    unittest.main()
