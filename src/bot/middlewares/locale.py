import typing as tp
from aiogram import types
from aiogram.utils.i18n import I18nMiddleware

from repositories.users.models import TelegramUser


# Only locales with populated translations are enabled; en/messages.po currently
# has empty msgstr entries and would otherwise render raw message keys.
SUPPORTED_LOCALES = frozenset({"ru"})


class Localization(I18nMiddleware):
    async def get_locale(
        self, event: types.TelegramObject, data: tp.Dict[str, tp.Any]
    ) -> str:
        if "tg_user" in data:
            user: TelegramUser = data["tg_user"]
            raw = (user.language_code or "").split("-", 1)[0].split("_", 1)[0].lower()
            if raw in SUPPORTED_LOCALES:
                return raw
        return "ru"
