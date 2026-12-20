from __future__ import annotations

import typing as tp

from aiogram import F, Router, types
from aiogram.fsm.context import FSMContext
from aiogram.utils.i18n import gettext as _

from repositories.coworking.models import COWORKING_ACTIONS, CoworkingStatus
from repositories.users.models import TelegramUser
from services.authorization import AdminRightFilter
from services.coworking import (
    CoworkingService,
    InvalidCoworkingDuration,
)
from utils.links import get_user_mention

from ..keyboards.coworking_admin import (
    CoworkingStatusCallback,
    coworking_admin_input_duration_keyboard,
    coworking_admin_keyboard,
)
from ..keyboards.menu import CoworkingMenuCallback
from .coworking_states import CoworkingStatusState


router: tp.Final[Router] = Router(name="coworking-admin")


def _autoclose_messages(user: TelegramUser) -> tuple[str, str]:
    mention = get_user_mention(user)
    user_message = _("🔑🔴 Коворкинг ITAM закрыт \n\nОтветственный: {mention}").format(
        mention=mention
    )
    admin_message = _(
        "<b>Коворкинг был автоматически закрыт в 22:00.</b>\n"
        "Ответственный: {mention}"
    ).format(mention=mention)
    return user_message, admin_message


@router.callback_query(
    CoworkingMenuCallback.filter(F.action == "admin_menu"),
    AdminRightFilter("coworking"),
)
async def coworking_admin_menu(
    callback: types.CallbackQuery,
    tg_user: TelegramUser,
    coworking_service: CoworkingService,
    state: FSMContext,
) -> None:
    if await state.get_state() is not None:
        await state.clear()
    status = await coworking_service.get_status()
    gain_control = bool(
        status and status.responsible_mention != get_user_mention(tg_user)
    )
    next_action: COWORKING_ACTIONS = (
        CoworkingStatus.CLOSE
        if status and status.status == CoworkingStatus.OPEN
        else CoworkingStatus.OPEN
    )
    message = _("coworking admin menu text")
    if not isinstance(callback.message, types.Message):
        await callback.answer(message, show_alert=True)
        return
    await callback.message.edit_text(
        message,
        reply_markup=coworking_admin_keyboard(
            CoworkingStatusCallback(action=next_action, gain_control=gain_control)
        ),
    )
    await callback.answer()


@router.callback_query(
    CoworkingStatusCallback.filter(F.action == None),
    AdminRightFilter("coworking"),
)
async def coworking_status_menu(
    callback: types.CallbackQuery, callback_data: CoworkingStatusCallback
) -> None:
    message = _("Меню администратора для управления статусом ковркинга")
    if not isinstance(callback.message, types.Message):
        await callback.answer(message, show_alert=True)
        return
    await callback.message.edit_text(
        message, reply_markup=coworking_admin_keyboard(callback_data)
    )
    await callback.answer()


@router.callback_query(
    CoworkingStatusCallback.filter(F.action == CoworkingStatus.GAIN_CONTROL),
    AdminRightFilter("coworking"),
)
async def coworking_gain_control(
    callback: types.CallbackQuery,
    tg_user: TelegramUser,
    coworking_service: CoworkingService,
) -> None:
    autoclose_message, autoclose_admin_message = _autoclose_messages(tg_user)
    await coworking_service.gain_control(
        tg_user,
        autoclose_message=autoclose_message,
        autoclose_admin_message=autoclose_admin_message,
    )
    message = _(
        "<b>Теперь вы отвественный за коворкинг</b>\n"
        "🟢 Коворкинг ITAM открыт \n\nОтветственный: {mention}"
    ).format(mention=get_user_mention(tg_user))
    if not isinstance(callback.message, types.Message):
        await callback.answer(message, show_alert=True)
        return
    await callback.message.edit_text(
        message,
        reply_markup=coworking_admin_keyboard(
            CoworkingStatusCallback(action=CoworkingStatus.CLOSE)
        ),
    )
    await callback.answer()


@router.callback_query(
    CoworkingStatusCallback.filter(
        (F.action == CoworkingStatus.CLOSE) & (F.input_duration == True)
    ),
    AdminRightFilter("coworking"),
)
async def coworking_duration_start(
    callback: types.CallbackQuery,
    state: FSMContext,
) -> None:
    await state.set_state(CoworkingStatusState.duration)
    message = _("Введите время в минутах")
    if not isinstance(callback.message, types.Message):
        await callback.answer(message, show_alert=True)
        return
    await callback.message.edit_text(
        message, reply_markup=coworking_admin_input_duration_keyboard()
    )
    await callback.answer()


@router.message(CoworkingStatusState.duration, AdminRightFilter("coworking"))
async def coworking_duration(
    message: types.Message,
    tg_user: TelegramUser,
    coworking_service: CoworkingService,
    state: FSMContext,
) -> None:
    try:
        duration = coworking_service.validate_duration(message.text)
    except InvalidCoworkingDuration as error:
        text = (
            _("Открытие коворкинга должно произойти до 20:00")
            if str(error) == "after_20_00"
            else _("Введите валидное число")
        )
        await message.answer(
            text, reply_markup=coworking_admin_input_duration_keyboard()
        )
        return
    await state.clear()
    await coworking_close(
        message,
        tg_user,
        CoworkingStatusCallback(action=CoworkingStatus.CLOSE, duration=duration),
        coworking_service,
    )


@router.callback_query(
    CoworkingStatusCallback.filter(
        (F.action == CoworkingStatus.CLOSE) & (F.duration != None)
    ),
    AdminRightFilter("coworking"),
)
async def coworking_close(
    event: types.CallbackQuery | types.Message,
    tg_user: TelegramUser,
    callback_data: CoworkingStatusCallback,
    coworking_service: CoworkingService,
) -> None:
    duration = callback_data.duration
    if duration is None:
        raise ValueError("Coworking close duration is required")
    mention = get_user_mention(tg_user)
    if duration == -1:
        message = _("🔑🔴 Коворкинг ITAM закрыт \n\nОтветственный: {mention}").format(
            mention=mention
        )
        reopen_message = None
    else:
        message = _(
            "🔑🔴 Коворкинг ITAM закрыт на {duration} минут "
            "\n\nОтветственный: {mention}"
        ).format(duration=duration, mention=mention)
        reopen_message = _(
            "🟢 Коворкинг ITAM открыт \n\nОтветственный: {mention}"
        ).format(mention=mention)
    await coworking_service.close(
        tg_user,
        duration=duration,
        notification_message=message,
        reopen_message=reopen_message,
    )
    markup = coworking_admin_keyboard(
        CoworkingStatusCallback(action=CoworkingStatus.OPEN)
    )
    if isinstance(event, types.CallbackQuery):
        if not isinstance(event.message, types.Message):
            await event.answer(message, show_alert=True)
            return
        await event.message.edit_text(message, reply_markup=markup)
        await event.answer()
    else:
        await event.answer(message, reply_markup=markup)


@router.callback_query(
    CoworkingStatusCallback.filter(F.action == CoworkingStatus.OPEN),
    AdminRightFilter("coworking"),
)
async def coworking_open(
    callback: types.CallbackQuery,
    tg_user: TelegramUser,
    coworking_service: CoworkingService,
) -> None:
    mention = get_user_mention(tg_user)
    message = _("🟢 Коворкинг ITAM открыт \n\nОтветственный: {mention}").format(
        mention=mention
    )
    autoclose_message, autoclose_admin_message = _autoclose_messages(tg_user)
    await coworking_service.open(
        tg_user,
        notification_message=message,
        autoclose_message=autoclose_message,
        autoclose_admin_message=autoclose_admin_message,
    )
    if not isinstance(callback.message, types.Message):
        await callback.answer(message, show_alert=True)
        return
    await callback.message.edit_text(
        message,
        reply_markup=coworking_admin_keyboard(
            CoworkingStatusCallback(action=CoworkingStatus.CLOSE)
        ),
    )
    await callback.answer()
