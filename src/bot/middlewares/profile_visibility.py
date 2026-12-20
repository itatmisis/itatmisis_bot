from __future__ import annotations

import typing as tp

from aiogram import BaseMiddleware, types
from aiogram.enums import ChatType
from aiogram.utils.i18n import gettext as _

from bot.keyboards.menu import profile_visibility_keyboard
from repositories.community import PostgresProfileRepository


class ProfileVisibilityGateMiddleware(BaseMiddleware):
    """Require a profile-visibility choice before private bot interactions."""

    def __init__(self, repository: PostgresProfileRepository) -> None:
        self.repository = repository

    @staticmethod
    def _private_message(update: types.Update) -> types.Message | None:
        if update.message and update.message.chat.type == ChatType.PRIVATE:
            return update.message
        callback = update.callback_query
        if (
            callback
            and isinstance(callback.message, types.Message)
            and callback.message.chat.type == ChatType.PRIVATE
        ):
            return callback.message
        return None

    @staticmethod
    def _is_allowed_gate_action(update: types.Update) -> bool:
        if update.message and (update.message.text or "").startswith("/start"):
            # The /start handler preserves event deep links on the gate buttons.
            return True
        callback_data = update.callback_query.data if update.callback_query else None
        return bool(
            callback_data
            and callback_data.startswith(
                ("profile_visibility:", "pd:", "cmslogin:", "aclogin:")
            )
        )

    async def __call__(
        self,
        handler: tp.Callable[
            [types.TelegramObject, dict[str, tp.Any]], tp.Awaitable[tp.Any]
        ],
        event: types.TelegramObject,
        data: dict[str, tp.Any],
    ) -> tp.Any:
        if not isinstance(event, types.Update):
            return await handler(event, data)
        message = self._private_message(event)
        user = data.get("event_from_user")
        if message is None or user is None or self._is_allowed_gate_action(event):
            return await handler(event, data)
        if await self.repository.visibility_decided(user.id):
            return await handler(event, data)

        await message.answer(
            _(
                "<b>Найди своих в ITAM</b>\n\n"
                "Открытый профиль помогает одногруппникам и участникам клубов найти тебя "
                "по группе и интересам, посмотреть достижения и понять, о чём с тобой "
                "можно пообщаться. В каталоге видны только те, кто сам согласился.\n\n"
                "Открыть твой профиль для участников ITAM? Настройку можно изменить позже."
            ),
            reply_markup=profile_visibility_keyboard(),
        )
        if event.callback_query:
            await event.callback_query.answer()
        return None
