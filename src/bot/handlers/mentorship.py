from __future__ import annotations

from aiogram import Router, types
from aiogram.filters import Command

from bot.keyboards.mentorship import MentorshipDecisionCallback
from repositories.community import PostgresShowcaseRepository
from repositories.users.models import TelegramUser
from community.showcase import MentorshipProgramSettingsUpdate
from services.audit import AdminAuditService


router = Router(name="mentorship")


@router.message(Command("set_mentorship_thread"))
async def set_mentorship_thread(
    message: types.Message,
    tg_user: TelegramUser,
    mentorship_repository: PostgresShowcaseRepository,
    audit_service: AdminAuditService,
) -> None:
    if message.chat.type not in {"group", "supergroup"}:
        await message.answer("Эту команду нужно отправить в теме группового чата.")
        return
    if message.message_thread_id is None:
        await message.answer("Откройте нужную тему чата и отправьте команду внутри неё.")
        return
    if not await mentorship_repository.can_manage_mentorship(tg_user.tg_id):
        await message.answer("Настроить тему может только менеджер менторской программы.")
        return
    await mentorship_repository.update_program_settings(
        MentorshipProgramSettingsUpdate(
            notification_chat_id=message.chat.id,
            notification_thread_id=message.message_thread_id,
        ),
        actor_id=tg_user.tg_id,
    )
    await audit_service.record(
        actor_id=tg_user.tg_id,
        action="mentorship.thread_bound",
        entity_type="community",
        entity_id="1",
        details={
            "notification_chat_id": message.chat.id,
            "notification_thread_id": message.message_thread_id,
        },
    )
    await message.answer(
        "Готово. Новые заявки будут приходить в эту тему; тестовая рассылка не запускалась."
    )


@router.callback_query(MentorshipDecisionCallback.filter())
async def decide_mentorship_request(
    callback: types.CallbackQuery,
    callback_data: MentorshipDecisionCallback,
    tg_user: TelegramUser,
    mentorship_repository: PostgresShowcaseRepository,
) -> None:
    if callback_data.decision not in {"accepted", "rejected"}:
        await callback.answer("Неизвестное действие", show_alert=True)
        return
    result = await mentorship_repository.respond_to_request(
        callback_data.request_id,
        mentor_user_id=tg_user.tg_id,
        decision=callback_data.decision,
    )
    if result is None:
        await callback.answer(
            "Этот запрос привязан к другому Telegram-аккаунту.",
            show_alert=True,
        )
        return
    if result not in {"accepted", "rejected"}:
        await callback.answer("Запрос уже обработан.", show_alert=True)
        return
    if isinstance(callback.message, types.Message):
        await callback.message.edit_reply_markup(reply_markup=None)
        await callback.message.answer(
            "Запрос принят. Пожалуйста, свяжитесь с менти по контакту выше."
            if result == "accepted"
            else "Запрос отклонён. Менеджер программы увидит новый статус."
        )
    await callback.answer("Решение сохранено")
