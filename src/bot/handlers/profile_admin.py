from __future__ import annotations

import datetime as dt
import typing as tp
from pathlib import Path

from aiogram import Bot, F, Router, types
from aiogram.fsm.context import FSMContext
from aiogram.utils.i18n import gettext as _

from repositories.users.models import TelegramUser
from services.authorization import AdminRightFilter
from services.profile import ProfileService
from utils.links import get_admin_invite_link
from utils.stats import users_table

from ..keyboards.profile import (
    AddAdminCallback,
    ProfileAdminMenuCallback,
    ProfileMenuCallback,
    admin_menu_keyboard,
    select_admin_rights_keyboard,
)
from ..settings import Settings
from .profile_states import ProfileAdminForm
from .profile_views import has_profile_admin_right


router: tp.Final[Router] = Router(name="profile-admin")


def _cancel_admin_input_keyboard() -> types.InlineKeyboardMarkup:
    return types.InlineKeyboardMarkup(
        inline_keyboard=[
            [
                types.InlineKeyboardButton(
                    text=_("❌ Отмена"),
                    callback_data=ProfileMenuCallback(action="admin_menu").pack(),
                )
            ]
        ]
    )


@router.callback_query(
    ProfileMenuCallback.filter(F.action == "admin_menu"),
    AdminRightFilter("profiles"),
)
async def profile_admin_menu(
    callback: types.CallbackQuery,
    tg_user: TelegramUser,
    state: FSMContext,
) -> None:
    await state.clear()
    message = _("Меню администратора")
    if not isinstance(callback.message, types.Message):
        await callback.answer(message, show_alert=True)
        return
    await callback.message.edit_text(
        message,
        reply_markup=admin_menu_keyboard(has_profile_admin_right(tg_user)),
    )
    await callback.answer()


@router.callback_query(
    ProfileAdminMenuCallback.filter(F.action == "export"),
    AdminRightFilter("profiles"),
)
async def profile_export_start(
    callback: types.CallbackQuery, state: FSMContext
) -> None:
    message = _(
        "Введите время среза базы данных в формате yyyy-mm-dd HH:MM:SS "
        "(Пример: 2001-09-11 12:00:00"
    )
    await state.set_state(ProfileAdminForm.timestamp)
    if not isinstance(callback.message, types.Message):
        await callback.answer(message, show_alert=True)
        return
    await callback.message.edit_text(
        message, reply_markup=_cancel_admin_input_keyboard()
    )
    await callback.answer()


@router.callback_query(
    ProfileAdminMenuCallback.filter(F.action == "add_admin"),
    AdminRightFilter("profiles"),
)
async def profile_invite_start(
    callback: types.CallbackQuery, tg_user: TelegramUser
) -> None:
    rights = tg_user.admin_rights.right_model
    selected = ",".join(str(right_id) for right_id in rights)
    if not isinstance(callback.message, types.Message):
        await callback.answer(_("Выберите права доступа"), show_alert=True)
        return
    await callback.message.edit_text(
        _("Выберите права доступа"),
        reply_markup=select_admin_rights_keyboard(rights, selected),
    )
    await callback.answer()


@router.message(ProfileAdminForm.timestamp, AdminRightFilter("profiles"))
async def profile_export(
    message: types.Message,
    tg_user: TelegramUser,
    state: FSMContext,
    profile_service: ProfileService,
) -> None:
    try:
        timestamp = dt.datetime.strptime(message.text or "", "%Y-%m-%d %H:%M:%S")
    except ValueError:
        await message.answer(
            _("Неверный формат даты"),
            reply_markup=_cancel_admin_input_keyboard(),
        )
        return
    await state.clear()
    await message.answer(_("Пожалуйста подождите..."))
    users = await profile_service.export_since(tg_user.tg_id, timestamp)
    filename = await users_table(tg_user.tg_id, users)
    try:
        await message.answer_document(types.FSInputFile(filename))
    finally:
        Path(filename).unlink(missing_ok=True)
    await message.answer(
        _("Меню администратора"),
        reply_markup=admin_menu_keyboard(has_profile_admin_right(tg_user)),
    )


@router.callback_query(AddAdminCallback.filter(), AdminRightFilter("profiles"))
async def profile_invite(
    callback: types.CallbackQuery,
    callback_data: AddAdminCallback,
    tg_user: TelegramUser,
    profile_service: ProfileService,
    settings: Settings,
    bot: Bot,
) -> None:
    value_data = callback_data.value
    if value_data is None:
        await callback.answer(_("Некорректное действие"), show_alert=True)
        return
    selected = callback_data.confirms.split(",") if callback_data.confirms else []
    if "_" in value_data:
        action, value = value_data.split("_", 1)
        if action == "rm" and value in selected:
            selected.remove(value)
        elif action != "rm" and value not in selected:
            selected.append(value)
        if not isinstance(callback.message, types.Message):
            await callback.answer(_("Меню недоступно"), show_alert=True)
            return
        await callback.message.edit_reply_markup(
            reply_markup=select_admin_rights_keyboard(
                tg_user.admin_rights.right_model, ",".join(selected)
            )
        )
        await callback.answer()
        return
    rights_ids = [int(value) for value in selected]
    code = await profile_service.create_admin_invite(tg_user.tg_id, rights_ids)
    text = _(
        "Ссылка для добавление администратора (действительна 30 минут): \n {url}"
    ).format(url=get_admin_invite_link(settings.bot_name, code))
    if callback.message is not None:
        await bot.delete_message(callback.message.chat.id, callback.message.message_id)
    await bot.send_message(tg_user.tg_id, text)
    await callback.answer(_("Пригласительная ссылка создана"))
    if isinstance(callback.message, types.Message):
        await callback.message.answer(
            _("Меню администратора"),
            reply_markup=admin_menu_keyboard(has_profile_admin_right(tg_user)),
        )
