from __future__ import annotations

import datetime as dt
import secrets
import typing as tp

from aiogram import F, Router, types
from aiogram.fsm.context import FSMContext
from aiogram.utils.i18n import gettext as _

from repositories.users.models import TelegramUser
from services.authorization import BroadcastAccessFilter
from services.broadcasts import BroadcastService

from ..keyboards.broadcast import (
    BroadcastCallback,
    broadcast_keyboard,
    confirm_broadcast_keyboard,
)
from .broadcast_state import BroadcastStates
from .broadcast_views import get_correct_back_callback


router: tp.Final[Router] = Router(name="broadcast-flow")


def _cancel_broadcast_keyboard(audience: str) -> types.InlineKeyboardMarkup:
    return types.InlineKeyboardMarkup(
        inline_keyboard=[
            [
                types.InlineKeyboardButton(
                    text=_("❌ Отмена"),
                    callback_data=BroadcastCallback(
                        action="reject", auditory=audience
                    ).pack(),
                )
            ]
        ]
    )


@router.callback_query(
    BroadcastCallback.filter(F.action == "menu"), BroadcastAccessFilter()
)
async def broadcast_menu(
    callback: types.CallbackQuery,
    callback_data: BroadcastCallback,
    broadcast_service: BroadcastService,
) -> None:
    message = _("broadcast menu text")
    audience = callback_data.auditory
    scheduled = await broadcast_service.list_pending(audience)
    if not isinstance(callback.message, types.Message):
        await callback.answer(message, show_alert=True)
        return
    await callback.message.edit_text(
        message,
        reply_markup=broadcast_keyboard(
            audience, get_correct_back_callback(audience), scheduled
        ),
    )
    await callback.answer()


@router.callback_query(
    BroadcastCallback.filter((F.action == "send") | (F.action == "schedule")),
    BroadcastAccessFilter(),
)
async def broadcast_input_text(
    callback: types.CallbackQuery,
    callback_data: BroadcastCallback,
    state: FSMContext,
) -> None:
    message = _("Введите текст для рассылки")
    if not isinstance(callback.message, types.Message):
        await callback.answer(message, show_alert=True)
        return
    await state.set_state(BroadcastStates.get_text)
    await state.set_data(
        {
            "auditory": callback_data.auditory,
            "action": callback_data.action,
            "request_id": secrets.token_hex(4),
        }
    )
    await callback.message.edit_text(
        message,
        reply_markup=_cancel_broadcast_keyboard(callback_data.auditory),
    )
    await callback.answer()


@router.message(BroadcastStates.get_text, BroadcastAccessFilter())
async def broadcast_input_date_or_confirm(
    message: types.Message,
    state: FSMContext,
) -> None:
    data = await state.get_data()
    action = data.get("action")
    audience = data.get("auditory")
    if not isinstance(audience, str) or not isinstance(message.text, str):
        await state.clear()
        await message.answer(_("Не удалось продолжить рассылку. Начните заново."))
        return
    if message.text.startswith("/"):
        await message.answer(
            _(
                "Текст рассылки не может начинаться с команды «/». "
                "Введите обычный текст или нажмите «Отмена»."
            ),
            reply_markup=_cancel_broadcast_keyboard(audience),
        )
        return
    await state.update_data(text=message.text)
    if action == "send":
        text = _(
            "Подтвердите отправку текста:\n {text}\n Получатели: {auditory}"
        ).format(text=message.text, auditory=audience)
        await state.set_state(BroadcastStates.confirm)
        await message.answer(
            text,
            reply_markup=confirm_broadcast_keyboard(
                audience, get_correct_back_callback(audience)
            ),
        )
        return
    if action == "schedule":
        await state.set_state(BroadcastStates.get_date)
        await message.answer(
            _("Введите дату и время в формате YYYY-MM-DD HH:MM"),
            reply_markup=_cancel_broadcast_keyboard(audience),
        )
        return
    await state.clear()
    await message.answer(_("Не удалось продолжить рассылку. Начните заново."))


@router.message(BroadcastStates.get_date, BroadcastAccessFilter())
async def broadcast_confirm_date(
    message: types.Message,
    state: FSMContext,
) -> None:
    data = await state.get_data()
    audience = data.get("auditory")
    text = data.get("text")
    if (
        not isinstance(audience, str)
        or not isinstance(text, str)
        or not isinstance(message.text, str)
    ):
        await state.clear()
        await message.answer(_("Не удалось продолжить рассылку. Начните заново."))
        return
    try:
        date = dt.datetime.strptime(message.text, "%Y-%m-%d %H:%M")
    except ValueError:
        await message.answer(_("Неверный формат даты"))
        return
    if date <= dt.datetime.now():
        await message.answer(_("Дата рассылки должна быть в будущем"))
        return
    await state.set_state(BroadcastStates.confirm)
    await state.update_data(date=date.isoformat())
    await message.answer(
        _(
            "Подтвердите отправку текста:\n {text}\n Получатели: {auditory}\n Дата и время: {date}"
        ).format(
            text=text,
            auditory=audience,
            date=date.strftime("%Y-%m-%d %H:%M"),
        ),
        reply_markup=confirm_broadcast_keyboard(
            audience, get_correct_back_callback(audience)
        ),
    )


@router.callback_query(
    BroadcastCallback.filter(F.action == "confirm"), BroadcastAccessFilter()
)
async def broadcast_confirm(
    callback: types.CallbackQuery,
    state: FSMContext,
    tg_user: TelegramUser,
    broadcast_service: BroadcastService,
) -> None:
    data = await state.get_data()
    audience = data.get("auditory")
    text = data.get("text")
    action = data.get("action")
    request_id = data.get("request_id")
    if (
        not isinstance(callback.message, types.Message)
        or not isinstance(audience, str)
        or not isinstance(text, str)
        or not isinstance(request_id, str)
    ):
        await state.clear()
        await callback.answer(_("Данные рассылки устарели"), show_alert=True)
        return
    if action == "send":
        run_at = dt.datetime.now()
        broadcast_id = f"{audience}_now_{request_id}"
        result_message = _("Рассылка поставлена в очередь")
    elif action == "schedule" and isinstance(data.get("date"), str):
        run_at = dt.datetime.fromisoformat(data["date"])
        broadcast_id = f"{audience}_{run_at.strftime('%Y%m%d%H%M')}_{request_id}"
        result_message = _("Рассылка запланирована")
    else:
        await state.clear()
        await callback.answer(_("Данные рассылки устарели"), show_alert=True)
        return
    _queued_id, created = await broadcast_service.enqueue(
        actor_id=tg_user.tg_id,
        audience=audience,
        message=text,
        run_at=run_at,
        broadcast_id=broadcast_id,
    )
    await state.clear()
    if created:
        await callback.message.edit_text(result_message, reply_markup=None)
        await callback.answer(result_message)
    else:
        await callback.answer(_("Рассылка уже была поставлена в очередь"))


@router.callback_query(
    BroadcastCallback.filter(F.action == "reject"), BroadcastAccessFilter()
)
async def broadcast_reject(
    callback: types.CallbackQuery,
    callback_data: BroadcastCallback,
    state: FSMContext,
    broadcast_service: BroadcastService,
) -> None:
    await state.clear()
    audience = callback_data.auditory
    scheduled = await broadcast_service.list_pending(audience)
    if not isinstance(callback.message, types.Message):
        await callback.answer(_("Меню недоступно"), show_alert=True)
        return
    await callback.message.edit_text(
        _("broadcast menu text"),
        reply_markup=broadcast_keyboard(
            audience, get_correct_back_callback(audience), scheduled
        ),
    )
    await callback.answer()


@router.callback_query(
    BroadcastCallback.filter(F.action.startswith("cancel_")),
    BroadcastAccessFilter(),
)
async def broadcast_cancel(
    callback: types.CallbackQuery,
    callback_data: BroadcastCallback,
    tg_user: TelegramUser,
    broadcast_service: BroadcastService,
) -> None:
    broadcast_id = callback_data.action.removeprefix("cancel_")
    cancelled = await broadcast_service.cancel(broadcast_id, tg_user.tg_id)
    audience = callback_data.auditory
    scheduled = await broadcast_service.list_pending(audience)
    if not isinstance(callback.message, types.Message):
        await callback.answer(_("Меню недоступно"), show_alert=True)
        return
    text = (
        _("удалена рассылка {job_id}").format(job_id=broadcast_id)
        if cancelled
        else _("Рассылка уже запущена или отменена")
    )
    await callback.message.edit_text(
        text,
        reply_markup=broadcast_keyboard(
            audience, get_correct_back_callback(audience), scheduled
        ),
    )
    await callback.answer()
