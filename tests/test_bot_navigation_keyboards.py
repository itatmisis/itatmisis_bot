from __future__ import annotations

import unittest
from unittest.mock import patch

from bot.keyboards.menu import coworking_menu_keyboard, menu_keyboard
from bot.keyboards.profile import profile_menu_keyboard


def button_texts(markup: object) -> list[str]:
    return [
        button.text
        for row in markup.inline_keyboard  # type: ignore[attr-defined]
        for button in row
    ]


class ClassicBotNavigationKeyboardTests(unittest.TestCase):
    def test_main_menu_has_mini_app_but_no_profile_button(self) -> None:
        with patch("bot.keyboards.menu._", side_effect=lambda value: value):
            texts = button_texts(menu_keyboard("https://itatmisis.ru/community/app/"))

        self.assertIn("✨ Открыть ITAM Community", texts)
        self.assertNotIn("⚙️ Профиль", texts)

    def test_active_first_day_route_has_a_direct_button(self) -> None:
        with patch("bot.keyboards.menu._", side_effect=lambda value: value):
            markup = menu_keyboard(
                "https://info.itatmisis.ru/app/",
                onboarding_url="https://info.itatmisis.ru/app/?onboarding=first-day-2026",
            )

        self.assertEqual(
            markup.inline_keyboard[0][0].text,
            "🎒 Пройти маршрут первого дня",
        )
        self.assertIn("onboarding=first-day-2026", markup.inline_keyboard[0][0].web_app.url)

    def test_coworking_menu_has_no_admin_button_for_admin(self) -> None:
        with patch("bot.keyboards.menu._", side_effect=lambda value: value):
            texts = button_texts(
                coworking_menu_keyboard(is_admin=True, subscribed=False)
            )

        self.assertNotIn("🔧 Меню администратора", texts)

    def test_legacy_profile_menu_has_no_admin_button(self) -> None:
        with patch("bot.keyboards.profile._", side_effect=lambda value: value):
            texts = button_texts(profile_menu_keyboard(is_admin=True))

        self.assertNotIn("🦺 Меню администратора", texts)


if __name__ == "__main__":
    unittest.main()
