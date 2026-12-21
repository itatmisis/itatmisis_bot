from contextlib import suppress
import logging

import asyncpg
from aiogram import F, Router
from aiogram.enums import ChatType
from aiogram.exceptions import TelegramBadRequest
from aiogram.types import CallbackQuery, Message

from community.tracking_outcomes import OutcomeRecorder, application_withdrawn
from community.notifications import CommunityNotificationService
from community.registration_confirmations import (
    CALLBACK_PREFIX, CONFIRMATION_PREFIX, REMINDER_REQUEST_ID, REQUEST_ID,
    ConfirmationAnswer, day_reminder_id,
)
from repositories.community.registration_confirmations import PostgresRegistrationConfirmations

router = Router(name="registration-confirmation")
log = logging.getLogger(__name__)


@router.callback_query(F.data.startswith(CALLBACK_PREFIX + ":"))
async def answer_registration_confirmation(
    callback: CallbackQuery,
    registration_confirmations: PostgresRegistrationConfirmations,
    registration_confirmation_notifications: CommunityNotificationService,
    track_outcome: OutcomeRecorder | None = None,
) -> None:
    parts = (callback.data or "").split(":")
    if (
        len(parts) != 3
        or parts[2] not in {"yes", "no"}
        or not isinstance(callback.message, Message)
        or callback.message.chat.type != ChatType.PRIVATE
        or callback.message.chat.id != callback.from_user.id
    ):
        await callback.answer("Запрос недоступен.", show_alert=True)
        return
    user_id = callback.from_user.id
    reminder = REMINDER_REQUEST_ID.fullmatch(parts[1])
    if reminder and int(reminder[1]) <= 2**63 - 1:
        broadcast_id = day_reminder_id(int(reminder[1]), user_id)
    elif REQUEST_ID.fullmatch(parts[1]):
        broadcast_id = CONFIRMATION_PREFIX + parts[1]
    else:
        await callback.answer("Запрос недоступен.", show_alert=True)
        return
    answer: ConfirmationAnswer = "confirmed" if parts[2] == "yes" else "declined"
    if not reminder and await registration_confirmations.is_test_delivery(broadcast_id, user_id):
        message = (
            "Тест: участие подтверждено. В реальной рассылке место сохранится."
            if answer == "confirmed"
            else "Тест: отказ получен. В реальной рассылке место освободится."
        )
        await callback.answer(message, show_alert=True)
        log.info("registration_confirmation_test response=%s", answer)
        return
    result = await registration_confirmations.respond(
        broadcast_id=broadcast_id,
        user_id=user_id,
        answer=answer,
    )
    if result is None:
        await callback.answer("Запрос уже неактуален. Проверьте регистрацию в ITAM Community.", show_alert=True)
        return
    application_withdrawn(track_outcome, user_id, result.withdrawal, "bot")
    synced = True
    if result.withdrawal_recipients:
        try:
            await registration_confirmation_notifications.sync_event_reminders(
                result.event_id, result.withdrawal_recipients
            )
        except (OSError, asyncpg.PostgresError) as error:
            synced = False
            log.warning("registration_confirmation_reminders outcome=failed error_type=%s", type(error).__name__)
    message = (
        "Участие подтверждено. Регистрация сохранена."
        if result.answer == "confirmed"
        else "Регистрация команды отменена."
        if result.whole_team
        else "Регистрация отменена."
    )
    await callback.answer(message, show_alert=True)
    if synced:
        with suppress(TelegramBadRequest):
            await callback.message.edit_reply_markup(reply_markup=None)
