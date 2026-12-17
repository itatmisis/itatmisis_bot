from __future__ import annotations

import re
import typing as tp

from aiogram import BaseMiddleware, types
from aiogram.enums import ChatType

from bot.keyboards.menu import (
    PersonalDataConsentCallback,
    personal_data_consent_keyboard,
)
from community.consents import PERSONAL_DATA_CONSENT_TEXT
from repositories.community import PostgresPersonalDataConsentRepository


_SAFE_START_PAYLOAD = re.compile(r"^[A-Za-z0-9_.-]{1,48}$")


def consent_prompt_text() -> str:
    # This middleware intentionally runs before user persistence and locale
    # selection, so the mandatory legal gate must not depend on i18n context.
    return (
        "<b>Согласие на обработку персональных данных</b>\n\n"
        "{consent_text}\n\n"
        "Чтобы продолжить, нажмите «👍 Даю согласие», затем — «Продолжить»."
    ).format(consent_text=PERSONAL_DATA_CONSENT_TEXT)


class PersonalDataConsentGateMiddleware(BaseMiddleware):
    """Require the current personal-data consent before private bot use."""

    def __init__(self, repository: PostgresPersonalDataConsentRepository) -> None:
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
    def _start_payload(update: types.Update) -> str:
        text = update.message.text if update.message else None
        if not text or not text.startswith("/start"):
            return ""
        parts = text.split(maxsplit=1)
        if len(parts) != 2 or not _SAFE_START_PAYLOAD.fullmatch(parts[1]):
            return ""
        return parts[1]

    async def __call__(
        self,
        handler: tp.Callable[
            [types.TelegramObject, dict[str, tp.Any]], tp.Awaitable[tp.Any]
        ],
        event: types.TelegramObject,
        data: dict[str, tp.Any],
    ) -> tp.Any:
        data["personal_data_consent_repository"] = self.repository
        if not isinstance(event, types.Update):
            return await handler(event, data)
        message = self._private_message(event)
        user = data.get("event_from_user")
        if message is None or user is None:
            return await handler(event, data)

        callback_data = event.callback_query.data if event.callback_query else None
        is_consent_action = bool(callback_data and callback_data.startswith("pd:"))
        has_consent = await self.repository.has_current(user_id=user.id)
        if has_consent:
            return await handler(event, data)

        # Consent interactions themselves must not enter general usage analytics.
        data["skip_bot_analytics"] = True
        if is_consent_action:
            try:
                consent_action = PersonalDataConsentCallback.unpack(callback_data or "")
            except ValueError:
                consent_action = None
            data["skip_user_persistence"] = not (
                consent_action is not None
                and consent_action.action == "submit"
                and consent_action.checked
            )
            return await handler(event, data)

        await message.answer(
            consent_prompt_text(),
            reply_markup=personal_data_consent_keyboard(
                start_payload=self._start_payload(event),
                translate=lambda text: text,
            ),
        )
        if event.callback_query:
            await event.callback_query.answer(
                "Сначала подтвердите согласие в сообщении ниже.",
                show_alert=True,
            )
        return None
