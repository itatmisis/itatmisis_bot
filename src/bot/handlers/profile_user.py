from __future__ import annotations

import typing as tp

from aiogram import F, Router, types
from aiogram.filters import Command, StateFilter
from aiogram.fsm.context import FSMContext
from aiogram.utils.i18n import gettext as _
from aiogram.utils.i18n import lazy_gettext as __

from repositories.users.models import TelegramUser
from services.profile import ProfileService
from utils.profanity import validate_clean_text
from services.profiles import (
    is_http_url,
    is_misis_email,
    normalize_educational_group,
    normalize_fio,
    parse_http_urls,
)

from ..keyboards.menu import MainMenuCallback, base_menu_reply_key
from ..keyboards.profile import (
    AVALIABLE_PROFESSIONS,
    AlumniStatusCallback,
    MajorCallback,
    MentorStatusCallback,
    ProfileMenuCallback,
    editing_keyboard,
    field_selector_menu,
    alumni_status_keyboard,
    majors_keyboard,
    mentor_status_keyboard,
    profile_menu_keyboard,
)
from .profile_state import (
    get_profile_draft,
    save_profile_draft,
    update_profile_draft,
)
from .profile_states import ProfileForm
from .profile_views import editing_text, has_profile_admin_right, profile_text


router: tp.Final[Router] = Router(name="profile-user")


@router.callback_query(MainMenuCallback.filter(F.next_menu_prefix == "profile"))
async def profile_menu_callback(
    callback: types.CallbackQuery, tg_user: TelegramUser
) -> None:
    message = profile_text(tg_user) + _("ProfileMenu text")
    if not isinstance(callback.message, types.Message):
        await callback.answer(message, show_alert=True)
        return
    await callback.message.edit_text(
        message,
        reply_markup=profile_menu_keyboard(has_profile_admin_right(tg_user)),
    )
    await callback.answer()


async def start_field_edit(
    state: FSMContext,
    callback: types.CallbackQuery,
    field: str | None,
    tg_user: TelegramUser,
) -> None:
    message = _("Error")
    markup: types.InlineKeyboardMarkup | None = None
    draft = await get_profile_draft(state, tg_user)
    if field == "public_name":
        message, markup = _(
            "Введите имя для профиля, поиска и рейтинга. Можно указать псевдоним."
        ), editing_keyboard(True)
        await state.set_state(ProfileForm.public_name)
    elif field == "fio":
        message, markup = _(
            "Введите фамилию, имя и отчество (если есть). ФИО доступно только "
            "вам и организаторам, другие участники его не увидят."
        ), editing_keyboard(True)
        await state.set_state(ProfileForm.fio)
    elif field == "email":
        message, markup = (
            _("Введи свой email в домене edu.misis.ru"),
            editing_keyboard(),
        )
        await state.set_state(ProfileForm.email)
    elif field == "educational_group":
        message, markup = (
            _("Введи свою учебную группу (пример: БИВТ)"),
            editing_keyboard(),
        )
        await state.set_state(ProfileForm.educational_group)
    elif field == "portfolio_link":
        message, markup = _(
            "Ссылка на портфолио с проектами (github/gitlab/notion/etc...)"
        ), editing_keyboard(True)
        await state.set_state(ProfileForm.portfolio_link)
    elif field == "majors":
        selected = ",".join(
            key
            for key, value in AVALIABLE_PROFESSIONS.items()
            if value in (draft.profile.majors or [])
        )
        message, markup = _(
            "Выбери направления разработки, в которых ты специализируешься"
        ), majors_keyboard(selected)
        await state.set_state(ProfileForm.majors)
    elif field == "skills":
        message, markup = _(
            "Выбери стек технологий с которымы ты хорошо знаком"
        ), editing_keyboard(True)
        await state.set_state(ProfileForm.skills)
    elif field == "external_links":
        message, markup = _(
            "Тут ты можешь оставить дополнительные ссылки на соцсети / резюме"
        ), editing_keyboard(True)
        await state.set_state(ProfileForm.external_links)
    elif field == "mentor_status":
        message, markup = _("Готов ли ты стать ментором"), mentor_status_keyboard()
        await state.set_state(ProfileForm.mentor_status)
    elif field == "company":
        message, markup = _(
            "Введи название компании, в которой ты работаешь, и должность (если есть)"
        ), editing_keyboard(True)
        await state.set_state(ProfileForm.company)
    elif field == "is_alumni":
        message, markup = _(
            "Укажите статус участника. Выпускникам приходят только общие сообщения, "
            "которые подходят выпускникам, и сервисные уведомления по их собственным записям."
        ), alumni_status_keyboard()
        await state.set_state(ProfileForm.is_alumni)
    if not isinstance(callback.message, types.Message):
        await callback.answer(message, show_alert=True)
        return
    await callback.message.edit_text(message, reply_markup=markup)
    await callback.answer()


@router.callback_query(ProfileMenuCallback.filter(F.action == None))
async def profile_menu(
    callback: types.CallbackQuery,
    state: FSMContext,
    tg_user: TelegramUser,
    profile_service: ProfileService,
) -> None:
    user = await save_profile_draft(profile_service, tg_user, state)
    message = profile_text(user) + _("ProfileMenu text")
    if not isinstance(callback.message, types.Message):
        await callback.answer(message, show_alert=True)
        return
    await callback.message.edit_text(
        message,
        reply_markup=profile_menu_keyboard(has_profile_admin_right(user)),
    )
    await callback.answer()


@router.callback_query(ProfileMenuCallback.filter(F.action == "user_form"))
@router.callback_query(ProfileMenuCallback.filter(F.action == "save"))
async def profile_save(
    callback: types.CallbackQuery,
    state: FSMContext,
    tg_user: TelegramUser,
    profile_service: ProfileService,
) -> None:
    user = await save_profile_draft(profile_service, tg_user, state)
    if not isinstance(callback.message, types.Message):
        await callback.answer(editing_text(user), show_alert=True)
        return
    await callback.message.edit_text(
        editing_text(user), reply_markup=field_selector_menu()
    )
    await callback.answer(_("Данные сохранены"))


@router.callback_query(ProfileMenuCallback.filter(F.action == "editing"))
async def profile_editing(
    callback: types.CallbackQuery,
    callback_data: ProfileMenuCallback,
    state: FSMContext,
    tg_user: TelegramUser,
) -> None:
    await start_field_edit(state, callback, callback_data.field, tg_user)


@router.message(StateFilter(ProfileForm), Command("cancel"))
@router.message(StateFilter(ProfileForm), F.text.casefold() == __("cancel"))
async def cancel_handler(message: types.Message, state: FSMContext) -> None:
    await state.clear()
    await message.answer(
        _("ProfileForm cancel message"), reply_markup=base_menu_reply_key()
    )
    await message.answer(_("ProfileMenu text"), reply_markup=profile_menu_keyboard())


async def _finish_text_field(
    message: types.Message,
    state: FSMContext,
    tg_user: TelegramUser,
    field: str,
    value: object,
) -> None:
    draft = await update_profile_draft(state, tg_user, field, value)
    await state.set_state(ProfileForm.editing)
    await message.answer(editing_text(draft), reply_markup=field_selector_menu())


@router.message(ProfileForm.public_name)
async def profile_public_name(
    message: types.Message, state: FSMContext, tg_user: TelegramUser
) -> None:
    value = " ".join((message.text or "").split())
    if not value or len(value) > 256:
        await message.answer(_("Введите имя длиной от 1 до 256 символов."))
        return
    try:
        validate_clean_text(value, field_label="Отображаемое имя")
    except ValueError as exc:
        await message.answer(str(exc))
        return
    await _finish_text_field(message, state, tg_user, "public_name", value)


@router.message(ProfileForm.fio)
async def profile_fio(
    message: types.Message, state: FSMContext, tg_user: TelegramUser
) -> None:
    value = normalize_fio(message.text)
    if value is None:
        await message.answer(
            _("ProfileForm error fio state"), reply_markup=base_menu_reply_key()
        )
        return
    await _finish_text_field(message, state, tg_user, "fio", value)


@router.message(ProfileForm.email)
async def profile_email(
    message: types.Message, state: FSMContext, tg_user: TelegramUser
) -> None:
    if not is_misis_email(message.text):
        await message.answer(
            _("ProfileForm error email state"), reply_markup=base_menu_reply_key()
        )
        return
    await _finish_text_field(message, state, tg_user, "email", message.text)


@router.message(ProfileForm.educational_group)
async def profile_group(
    message: types.Message, state: FSMContext, tg_user: TelegramUser
) -> None:
    value = normalize_educational_group(message.text)
    if value is None:
        await message.answer(
            _("ProfileForm error group state"), reply_markup=base_menu_reply_key()
        )
        return
    try:
        validate_clean_text(value, field_label="Учебная группа")
    except ValueError as exc:
        await message.answer(str(exc))
        return
    await _finish_text_field(message, state, tg_user, "educational_group", value)


@router.message(ProfileForm.portfolio_link)
async def profile_portfolio(
    message: types.Message, state: FSMContext, tg_user: TelegramUser
) -> None:
    if not is_http_url(message.text):
        await message.answer(
            _("ProfileForm error github state"), reply_markup=base_menu_reply_key()
        )
        return
    await _finish_text_field(message, state, tg_user, "portfolio_link", message.text)


@router.callback_query(MajorCallback.filter())
async def profile_majors(
    callback: types.CallbackQuery,
    callback_data: MajorCallback,
    state: FSMContext,
    tg_user: TelegramUser,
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
            reply_markup=majors_keyboard(",".join(selected))
        )
        await callback.answer()
        return
    values = [AVALIABLE_PROFESSIONS[major] for major in selected]
    draft = await update_profile_draft(state, tg_user, "majors", values)
    await state.set_state(ProfileForm.editing)
    if not isinstance(callback.message, types.Message):
        await callback.answer(_("Меню недоступно"), show_alert=True)
        return
    await callback.message.edit_text(
        editing_text(draft), reply_markup=field_selector_menu()
    )
    await callback.answer()


@router.message(ProfileForm.skills)
async def profile_skills(
    message: types.Message, state: FSMContext, tg_user: TelegramUser
) -> None:
    if not message.text:
        await message.answer(
            _("ProfileForm error skills state"), reply_markup=base_menu_reply_key()
        )
        return
    skills = [part.strip() for part in message.text.split(",") if part.strip()]
    try:
        for skill in skills:
            validate_clean_text(skill, field_label="Навыки")
        validate_clean_text(message.text, field_label="Навыки")
    except ValueError as exc:
        await message.answer(str(exc))
        return
    await _finish_text_field(
        message,
        state,
        tg_user,
        "skills",
        skills,
    )


@router.message(ProfileForm.external_links)
async def profile_links(
    message: types.Message, state: FSMContext, tg_user: TelegramUser
) -> None:
    urls = parse_http_urls(message.text)
    if urls is None:
        await message.answer(
            _("Не смог открыть ссылку: {url}").format(url=message.text)
        )
        return
    await _finish_text_field(message, state, tg_user, "external_links", urls)


@router.callback_query(MentorStatusCallback.filter())
async def profile_mentor(
    callback: types.CallbackQuery,
    callback_data: MentorStatusCallback,
    state: FSMContext,
    tg_user: TelegramUser,
) -> None:
    draft = await update_profile_draft(
        state, tg_user, "mentor_status", callback_data.ready
    )
    await state.set_state(ProfileForm.editing)
    if not isinstance(callback.message, types.Message):
        await callback.answer(_("Меню недоступно"), show_alert=True)
        return
    await callback.message.edit_text(
        editing_text(draft), reply_markup=field_selector_menu()
    )
    await callback.answer()


@router.callback_query(AlumniStatusCallback.filter())
async def profile_alumni_status(
    callback: types.CallbackQuery,
    callback_data: AlumniStatusCallback,
    state: FSMContext,
    tg_user: TelegramUser,
) -> None:
    draft = await update_profile_draft(
        state, tg_user, "is_alumni", callback_data.is_alumni
    )
    await state.set_state(ProfileForm.editing)
    if not isinstance(callback.message, types.Message):
        await callback.answer(_("Меню недоступно"), show_alert=True)
        return
    await callback.message.edit_text(
        editing_text(draft), reply_markup=field_selector_menu()
    )
    await callback.answer(_("Статус участника выбран"))


@router.message(ProfileForm.company)
async def profile_company(
    message: types.Message, state: FSMContext, tg_user: TelegramUser
) -> None:
    if not message.text:
        await message.answer(
            _("ProfileForm error company state"), reply_markup=base_menu_reply_key()
        )
        return
    try:
        validate_clean_text(message.text, field_label="Компания")
    except ValueError as exc:
        await message.answer(str(exc))
        return
    await _finish_text_field(message, state, tg_user, "company", message.text)
