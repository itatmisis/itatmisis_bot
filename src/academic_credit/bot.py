from aiogram import F, Router
from aiogram.filters import CommandStart
from aiogram.filters.command import CommandObject
from aiogram.types import (
    CallbackQuery,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    Message,
)

from academic_credit.login import confirm_login
from academic_credit.models import CreditError


router = Router(name="academic-credit")


@router.message(CommandStart(deep_link=True, magic=F.args.startswith("credit_")))
async def login_start(message: Message, command: CommandObject):
    token = (command.args or "")[7:]
    await login_prompt(message, token)


async def login_prompt(message: Message, token: str):
    if len(token) != 32:
        await message.answer("Ссылка для входа недействительна. Начните вход заново.")
        return
    await message.answer(
        "Подтвердите вход в кабинет достижений на компьютере. Нажимайте кнопку, только если вы сами начали этот вход.",
        reply_markup=InlineKeyboardMarkup(
            inline_keyboard=[
                [
                    InlineKeyboardButton(
                        text="Подтвердить вход", callback_data="aclogin:" + token
                    )
                ]
            ]
        ),
    )


@router.callback_query(F.data.startswith("aclogin:"))
async def login_confirm(callback: CallbackQuery, credit_service):
    if callback.data is None:
        await callback.answer("Ссылка для входа недействительна.", show_alert=True)
        return
    try:
        await confirm_login(credit_service, callback.from_user.id, callback.data[8:])
    except CreditError as error:
        await callback.answer(str(error), show_alert=True)
        return
    await callback.answer("Вход подтверждён. Вернитесь в браузер.", show_alert=True)
    if isinstance(callback.message, Message):
        await callback.message.edit_text(
            "Вход в кабинет достижений подтверждён. Вернитесь в браузер."
        )
