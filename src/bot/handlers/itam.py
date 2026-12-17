import asyncio
import typing as tp
from aiogram import Bot, types, Router, F

from aiogram.filters import and_f
from aiogram.utils.i18n import gettext as _
from aiogram.fsm.state import StatesGroup, State
from aiogram.fsm.context import FSMContext


from repositories.users.models import TelegramUser
from bot.settings import Settings
from services.authorization import has_admin_right

import datetime as dt

from ..keyboards.menu import MainMenuCallback
from ..keyboards.itam import (
    itam_menu,
    digest_keyborad,
    ITAMMenuCallback,
    DigestMenuCallback,
)

router: tp.Final[Router] = Router(name="itam")


def has_admin_rights_itam(tg_user: TelegramUser) -> bool:
    return has_admin_right(tg_user, "itam_broadcast")


def has_admin_rights_digest(tg_user: TelegramUser) -> bool:
    return has_admin_right(tg_user, "digest")


@router.callback_query(MainMenuCallback.filter(F.next_menu_prefix == "ITAM"))
async def itam_menu_callback(
    callback: types.CallbackQuery,
    tg_user: TelegramUser,
    settings: Settings,
):
    msg_text = _("ITAM menu")
    if not isinstance(callback.message, types.Message):
        await callback.answer(msg_text, show_alert=True)
        return
    await callback.message.edit_text(
        text=msg_text,
        reply_markup=itam_menu(
            is_admin=has_admin_rights_itam(tg_user),
            mini_app_url=settings.mini_app_url if settings.mini_app_enabled else None,
        ),
    )
    await callback.answer()


@router.callback_query(ITAMMenuCallback.filter(F.action == "contacts"))
async def itam_contacts_callback(
    callback: types.CallbackQuery,
    tg_user: TelegramUser,
    settings: Settings,
):
    msg_text = _("ITAM contacts")
    if not isinstance(callback.message, types.Message):
        await callback.answer(msg_text, show_alert=True)
        return
    await callback.message.edit_text(
        text=msg_text,
        reply_markup=itam_menu(
            in_contacts=True,
            is_admin=has_admin_rights_itam(tg_user),
            mini_app_url=settings.mini_app_url if settings.mini_app_enabled else None,
        ),
        disable_web_page_preview=True,
    )
    await callback.answer()


@router.callback_query(ITAMMenuCallback.filter(F.action == "about"))
async def itam_about_callback(
    callback: types.CallbackQuery,
    tg_user: TelegramUser,
    settings: Settings,
):
    msg_text = _("ITAM menu")
    if not isinstance(callback.message, types.Message):
        await callback.answer(msg_text, show_alert=True)
        return
    await callback.message.edit_text(
        text=msg_text,
        reply_markup=itam_menu(
            is_admin=has_admin_rights_itam(tg_user),
            mini_app_url=settings.mini_app_url if settings.mini_app_enabled else None,
        ),
    )
    await callback.answer()
