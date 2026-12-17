from __future__ import annotations

import datetime as dt
import typing as tp

from aiogram import F, Router, types
from aiogram.utils.i18n import gettext as _

from repositories.coworking.models import CoworkingStatus
from repositories.users.models import TelegramUser
from services.authorization import has_admin_right
from services.coworking import CoworkingService

from ..keyboards.menu import (
    CoworkingMenuCallback,
    MainMenuCallback,
    SubscriptionCallback,
    coworking_menu_keyboard,
)


router: tp.Final[Router] = Router(name="coworking-user")


def can_manage_coworking(user: TelegramUser) -> bool:
    return has_admin_right(user, "coworking")


@router.callback_query(MainMenuCallback.filter(F.next_menu_prefix == "coworking"))
async def coworking_menu(
    callback: types.CallbackQuery,
    tg_user: TelegramUser,
    coworking_service: CoworkingService,
) -> None:
    subscribed = await coworking_service.is_subscribed(tg_user.tg_id)
    message = _("coworking menu text")
    if not isinstance(callback.message, types.Message):
        await callback.answer(message, show_alert=True)
        return
    await callback.message.edit_text(
        message,
        reply_markup=coworking_menu_keyboard(can_manage_coworking(tg_user), subscribed),
    )
    await callback.answer()


@router.callback_query(CoworkingMenuCallback.filter(F.action == "status"))
async def coworking_status(
    callback: types.CallbackQuery,
    tg_user: TelegramUser,
    coworking_service: CoworkingService,
) -> None:
    status = await coworking_service.get_status()
    subscribed = await coworking_service.is_subscribed(tg_user.tg_id)
    if status is None:
        message = _("coworking status text if status is None")
    elif status.duration:
        message = _("coworking closed until {due} {mention}").format(
            due=(status.time + dt.timedelta(minutes=status.duration)).strftime("%H:%M"),
            mention=status.responsible_mention,
        )
    elif status.status == CoworkingStatus.OPEN:
        message = _("coworking open {mention}").format(
            mention=status.responsible_mention
        )
    else:
        message = _("coworking closed {mention}").format(
            mention=status.responsible_mention
        )
    if not isinstance(callback.message, types.Message):
        await callback.answer(message, show_alert=True)
        return
    await callback.message.edit_text(
        message,
        reply_markup=coworking_menu_keyboard(
            can_manage_coworking(tg_user), subscribed, in_status=True
        ),
    )
    await callback.answer()


@router.callback_query(SubscriptionCallback.filter(F.subscribed == True))
async def coworking_unsubscribe(
    callback: types.CallbackQuery,
    tg_user: TelegramUser,
    coworking_service: CoworkingService,
) -> None:
    await coworking_service.subscribe(tg_user.tg_id, False)
    message = _("Ты отписался от уведомлений о статусе коворкинга")
    if not isinstance(callback.message, types.Message):
        await callback.answer(message, show_alert=True)
        return
    await callback.message.edit_text(
        message,
        reply_markup=coworking_menu_keyboard(can_manage_coworking(tg_user), False),
    )
    await callback.answer()


@router.callback_query(SubscriptionCallback.filter(F.subscribed == False))
async def coworking_subscribe(
    callback: types.CallbackQuery,
    tg_user: TelegramUser,
    coworking_service: CoworkingService,
) -> None:
    await coworking_service.subscribe(tg_user.tg_id, True)
    message = _("Ты подписался на уведомления о статусе коворкинга")
    if not isinstance(callback.message, types.Message):
        await callback.answer(message, show_alert=True)
        return
    await callback.message.edit_text(
        message,
        reply_markup=coworking_menu_keyboard(can_manage_coworking(tg_user), True),
    )
    await callback.answer()
