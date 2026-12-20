"""
- coworking
- profile

"""

import typing as tp
import logging
from dataclasses import dataclass
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from aiogram import types, Router, F

from aiogram.filters import CommandStart, Command, StateFilter, or_f
from aiogram.filters.command import CommandObject
from aiogram.fsm.context import FSMContext
from aiogram.exceptions import TelegramBadRequest
from aiogram.utils.markdown import hbold
from aiogram.utils.i18n import gettext as _
from bot.settings import Settings
from community.event_registration import (
    EventRegistrationError,
    EventRegistrationResult,
    EventRegistrationService,
)

from services.profile import ProfileService

from ..keyboards.menu import (
    MainMenuCallback,
    PersonalDataConsentCallback,
    ProfileVisibilityCallback,
    base_menu_reply_key,
    menu_keyboard,
    personal_data_consent_keyboard,
    profile_visibility_keyboard,
)

from repositories.users.models import TelegramUser
from repositories.community import (
    PostgresPersonalDataConsentRepository,
    PostgresCmsAuthRepository,
    PostgresProfileRepository,
    PostgresOnboardingRepository,
)
from repositories.community.cms_auth import TOKEN as CMS_LOGIN_TOKEN


router: tp.Final[Router] = Router(name="common")
log = logging.getLogger(__name__)


async def _edit_callback_message(
    callback: types.CallbackQuery,
    text: str,
    markup: types.InlineKeyboardMarkup,
) -> None:
    if not isinstance(callback.message, types.Message):
        await callback.answer(text=text, show_alert=True)
        return
    try:
        await callback.message.edit_text(text, reply_markup=markup)
    except TelegramBadRequest as error:
        if "message is not modified" not in error.message.lower():
            raise
    await callback.answer()


@dataclass(frozen=True)
class StartTarget:
    event_id: int = 0
    register_event: bool = False
    handled: bool = False


def _start_target_from_payload(payload: str) -> StartTarget:
    for prefix, register_event in (("event_", False), ("register_", True)):
        if not payload.startswith(prefix):
            continue
        value = payload.removeprefix(prefix)
        if value.isdigit() and int(value) > 0:
            return StartTarget(event_id=int(value), register_event=register_event)
    return StartTarget()


async def _cms_login_prompt(message: types.Message, token: str) -> None:
    callback_data = f"cmslogin:{token}"
    if (
        not CMS_LOGIN_TOKEN.fullmatch(token)
        or len(callback_data.encode("utf-8")) > 64
    ):
        await message.answer(
            _("Ссылка для входа недействительна. Начните вход заново.")
        )
        return
    await message.answer(
        _(
            "Подтвердите вход в CMS ITAM в браузере. "
            "Нажимайте «Подтвердить вход», только если вы сами начали этот вход."
        ),
        reply_markup=types.InlineKeyboardMarkup(
            inline_keyboard=[
                [
                    types.InlineKeyboardButton(
                        text=_("Подтвердить вход"),
                        callback_data=callback_data,
                    ),
                    types.InlineKeyboardButton(
                        text=_("Отменить"),
                        callback_data="cmslogin:cancel",
                    ),
                ]
            ]
        ),
    )


async def _apply_start_payload(
    message: types.Message,
    *,
    payload: str,
    tg_user: TelegramUser,
    profile_service: ProfileService,
    cms_login_repository: PostgresCmsAuthRepository,
) -> StartTarget:
    del cms_login_repository
    if payload.startswith('credit_'):
        from academic_credit.bot import login_prompt
        await login_prompt(message, payload[7:])
        return StartTarget(handled=True)
    if payload.startswith("cms_"):
        token = payload.removeprefix("cms_")
        await _cms_login_prompt(message, token)
        return StartTarget(handled=True)
    target = _start_target_from_payload(payload)
    if not target.event_id and payload and payload != "broadcast":
        code = payload.removeprefix("invite_")
        try:
            await profile_service.activate_admin_invite(tg_user.tg_id, code)
            await message.answer(
                _(
                    "Права администратора активированы. Управление событиями, "
                    "чекином, контентом и рассылками доступно в ITAM Community."
                )
            )
        except (ValueError, PermissionError):
            log.info("event=admin_invite_activation outcome=rejected")
            await message.answer(
                _("Ссылка приглашения недействительна или уже использована.")
            )
    return target


def _event_markup(
    event_id: int, settings: Settings
) -> types.InlineKeyboardMarkup | None:
    if not event_id or not settings.mini_app_enabled:
        return None
    return types.InlineKeyboardMarkup(
        inline_keyboard=[
            [
                types.InlineKeyboardButton(
                    text=_("Открыть мероприятие"),
                    web_app=types.WebAppInfo(
                        url=mini_app_deep_link(
                            settings.mini_app_url,
                            "event",
                            str(event_id),
                            source="bot",
                            medium="telegram",
                            content="start_event",
                        )
                    ),
                )
            ]
        ]
    )


async def _send_welcome(
    message: types.Message,
    *,
    tg_user: TelegramUser,
    settings: Settings,
    event_id: int = 0,
    onboarding_slug: str | None = None,
) -> None:
    username = hbold(tg_user.username or tg_user.first_name)
    await message.answer(
        text=_(
            "Привет, {username}! 👋\n\n"
            "В ITAM Community собраны афиша, курсы, клубы и возможности. "
            "Для открытых мероприятий регистрация не обязательна: «Добавить в планы» "
            "нужно только ради напоминания. Если мест мало, мы явно покажем, что нужна заявка.\n\n"
            "На мероприятии нажми «Чекин» и отсканируй QR организатора "
            "или отправь фото этого QR-кода сюда в чат. Код быстро обновляется: "
            "отправляй свежий снимок сразу."
            + (
                "\n\n🎒 Сейчас открыт маршрут первого дня: заполни профиль, "
                "выбери клуб, изучи возможности и познакомься с тремя клубами на стойках. "
                "За полный маршрут получишь набор стикеров ITAM."
                if onboarding_slug
                else ""
            )
        ).format(username=username),
        reply_markup=_event_markup(event_id, settings)
        or menu_keyboard(
            settings.mini_app_url if settings.mini_app_enabled else None,
            onboarding_url=(
                mini_app_deep_link(
                    settings.mini_app_url,
                    "onboarding",
                    onboarding_slug,
                    source="bot",
                    medium="telegram",
                    campaign=onboarding_slug,
                    content="first_day_route",
                )
                if settings.mini_app_enabled and onboarding_slug
                else None
            ),
        ),
    )
    await message.answer(
        text=_("Кнопка главного меню останется под полем ввода."),
        reply_markup=base_menu_reply_key(),
    )


async def _ask_profile_visibility(
    message: types.Message,
    *,
    target: StartTarget = StartTarget(),
) -> None:
    await message.answer(
        text=_(
            "<b>Найди своих в ITAM</b>\n\n"
            "Открытый профиль помогает одногруппникам и участникам клубов найти тебя "
            "по группе и интересам, посмотреть достижения и понять, о чём с тобой "
            "можно пообщаться. В каталоге видны только те, кто сам согласился.\n\n"
            "Открыть твой профиль для участников ITAM? Настройку можно изменить позже."
        ),
        reply_markup=profile_visibility_keyboard(
            event_id=target.event_id,
            register_event=target.register_event,
        ),
    )


def _registration_message(result: EventRegistrationResult) -> str:
    title = hbold(result.event_title)
    if result.outcome == "planned":
        return _(
            "Готово: {title} добавлено в планы. Бот напомнит перед началом. "
            "На открытое мероприятие можно прийти и без предварительной регистрации."
        ).format(title=title)
    if result.outcome == "already_planned":
        return _("{title} уже в твоих планах. Бот напомнит перед началом.").format(
            title=title
        )
    if result.outcome == "application_approved":
        return _("Готово: ты зарегистрирован на {title}.").format(title=title)
    if result.outcome == "application_submitted":
        return _(
            "Заявка на {title} отправлена. Организатор сообщит о решении отдельным сообщением."
        ).format(title=title)
    if result.outcome == "application_waitlisted":
        return _(
            "Ты в листе ожидания на {title}. Бот сообщит, если появится место."
        ).format(title=title)
    if result.outcome == "application_rejected":
        return _(
            "Предыдущая заявка на {title} закрыта. Уточни возможность участия у организатора."
        ).format(title=title)
    return _(
        "Предыдущая заявка на {title} отозвана. Открой карточку мероприятия, чтобы проверить условия участия."
    ).format(title=title)


async def _complete_start(
    message: types.Message,
    *,
    target: StartTarget,
    tg_user: TelegramUser,
    settings: Settings,
    event_registration_service: EventRegistrationService,
    onboarding_repository: PostgresOnboardingRepository,
) -> None:
    onboarding_slug = await onboarding_repository.active_slug_for_user(
        user_id=tg_user.tg_id
    )
    if not target.register_event:
        await _send_welcome(
            message,
            tg_user=tg_user,
            settings=settings,
            event_id=target.event_id,
            onboarding_slug=onboarding_slug,
        )
        return
    try:
        result = await event_registration_service.register(
            event_id=target.event_id,
            user_id=tg_user.tg_id,
        )
        text = _registration_message(result)
    except EventRegistrationError as error:
        if error.code == "capacity_reached":
            text = _(
                "Мест уже нет, и лист ожидания закрыт. Открой карточку мероприятия, чтобы проверить условия участия."
            )
        elif error.code == "form_required":
            text = _(
                "Для регистрации заполните короткую форму в карточке мероприятия."
            )
        else:
            text = _(
                "Не получилось зарегистрироваться. Мероприятие ещё не опубликовано, отменено или уже завершилось."
            )
    await message.answer(
        text=text,
        reply_markup=_event_markup(target.event_id, settings)
        or menu_keyboard(
            settings.mini_app_url if settings.mini_app_enabled else None,
            onboarding_url=(
                mini_app_deep_link(
                    settings.mini_app_url,
                    "onboarding",
                    onboarding_slug,
                    source="bot",
                    medium="telegram",
                    campaign=onboarding_slug,
                    content="first_day_route",
                )
                if settings.mini_app_enabled and onboarding_slug
                else None
            ),
        ),
    )


def mini_app_deep_link(
    base_url: str,
    key: str,
    value: str,
    *,
    source: str | None = None,
    medium: str | None = None,
    campaign: str | None = None,
    content: str | None = None,
    delivery_id: str | None = None,
) -> str:
    parsed = urlsplit(base_url)
    query = dict(parse_qsl(parsed.query, keep_blank_values=True))
    query[key] = value
    safe: dict[str, str] = {}
    if source:
        safe["source"] = source
    if medium:
        safe["medium"] = medium
    if campaign:
        safe["campaign"] = campaign
    if content:
        safe["content"] = content
    if delivery_id:
        safe["delivery"] = delivery_id
    for name, raw_value in safe.items():
        normalized = raw_value.strip().lower()[:128]
        if normalized and all(
            character.isalnum() or character in "_.:-" for character in normalized
        ):
            query[name] = normalized
    return urlunsplit(
        (parsed.scheme, parsed.netloc, parsed.path, urlencode(query), parsed.fragment)
    )


@router.message(StateFilter("*"), Command("cancel"))
async def global_cancel_handler(
    message: types.Message,
    state: FSMContext,
    settings: Settings | None = None,
) -> None:
    current_state = await state.get_state()
    await state.clear()
    if current_state is None:
        await message.answer(
            _("Нет активного действия для отмены."),
            reply_markup=base_menu_reply_key(),
        )
        return
    await message.answer(
        _("Действие отменено."),
        reply_markup=base_menu_reply_key(),
    )
    await message.answer(
        _(
            "Выбери нужный раздел. Афиша и возможности открываются в ITAM Community."
        ),
        reply_markup=menu_keyboard(
            settings.mini_app_url
            if settings is not None and settings.mini_app_enabled
            else None
        ),
    )


@router.callback_query(F.data == "cmslogin:cancel")
async def cms_login_cancel_callback(callback: types.CallbackQuery) -> None:
    await callback.answer(_("Вход в CMS отменён."))
    if isinstance(callback.message, types.Message):
        await callback.message.edit_text(_("Вход в CMS отменён."))


@router.callback_query(F.data.startswith("cmslogin:"))
async def cms_login_confirm_callback(
    callback: types.CallbackQuery,
    tg_user: TelegramUser,
    cms_login_repository: PostgresCmsAuthRepository,
) -> None:
    if callback.data is None:
        await callback.answer(
            _("Ссылка для входа недействительна."), show_alert=True
        )
        return
    token = callback.data.removeprefix("cmslogin:")
    try:
        approved = await cms_login_repository.approve_challenge(
            token=token,
            user_id=tg_user.tg_id,
        )
    except ValueError:
        approved = False
    text = _(
        "Вход подтверждён. Вернитесь в браузер — CMS откроется автоматически."
        if approved
        else "Ссылка для входа устарела или у вас нет доступа к CMS."
    )
    await callback.answer(text, show_alert=True)
    if isinstance(callback.message, types.Message):
        await callback.message.edit_text(text)


@router.message(StateFilter("*"), CommandStart())
async def command_start_handler(
    message: types.Message,
    command: CommandObject,
    state: FSMContext,
    tg_user: TelegramUser,
    settings: Settings,
    profile_service: ProfileService,
    community_profile_repository: PostgresProfileRepository,
    event_registration_service: EventRegistrationService,
    cms_login_repository: PostgresCmsAuthRepository,
    onboarding_repository: PostgresOnboardingRepository,
) -> None:
    await state.clear()
    target = await _apply_start_payload(
        message,
        payload=command.args or "",
        tg_user=tg_user,
        profile_service=profile_service,
        cms_login_repository=cms_login_repository,
    )

    if target.handled:
        return

    if message.from_user is None:
        return
    if not await community_profile_repository.visibility_decided(tg_user.tg_id):
        await _ask_profile_visibility(message, target=target)
        return
    await _complete_start(
        message,
        target=target,
        tg_user=tg_user,
        settings=settings,
        event_registration_service=event_registration_service,
        onboarding_repository=onboarding_repository,
    )


@router.callback_query(PersonalDataConsentCallback.filter())
async def personal_data_consent_callback(
    callback: types.CallbackQuery,
    callback_data: PersonalDataConsentCallback,
    event_update: types.Update,
    settings: Settings,
    profile_service: ProfileService,
    community_profile_repository: PostgresProfileRepository,
    personal_data_consent_repository: PostgresPersonalDataConsentRepository,
    event_registration_service: EventRegistrationService,
    cms_login_repository: PostgresCmsAuthRepository,
    onboarding_repository: PostgresOnboardingRepository,
    tg_user: TelegramUser | None = None,
) -> None:
    if callback_data.action == "toggle":
        if not isinstance(callback.message, types.Message):
            await callback.answer(_("Не удалось обновить выбор."), show_alert=True)
            return
        try:
            await callback.message.edit_reply_markup(
                reply_markup=personal_data_consent_keyboard(
                    checked=not callback_data.checked,
                    start_payload=callback_data.start_payload,
                )
            )
        except TelegramBadRequest as error:
            if "message is not modified" not in error.message.lower():
                raise
        await callback.answer()
        return

    if not callback_data.checked:
        await callback.answer(
            _("Нажмите «👍 Даю согласие», затем — «Продолжить»."),
            show_alert=True,
        )
        return

    if tg_user is None:
        await callback.answer(_("Не удалось определить пользователя."), show_alert=True)
        return

    status = await personal_data_consent_repository.accept(
        user_id=tg_user.tg_id,
        source="bot_onboarding",
        telegram_update_id=event_update.update_id,
    )
    if not status.accepted:
        await callback.answer(_("Не удалось сохранить согласие."), show_alert=True)
        return
    if not isinstance(callback.message, types.Message):
        await callback.answer(_("Согласие сохранено."))
        return

    await callback.message.edit_text(_("Согласие сохранено."))
    await callback.answer()
    target = await _apply_start_payload(
        callback.message,
        payload=callback_data.start_payload,
        tg_user=tg_user,
        profile_service=profile_service,
        cms_login_repository=cms_login_repository,
    )
    if target.handled:
        return
    if not await community_profile_repository.visibility_decided(tg_user.tg_id):
        await _ask_profile_visibility(callback.message, target=target)
        return
    await _complete_start(
        callback.message,
        target=target,
        tg_user=tg_user,
        settings=settings,
        event_registration_service=event_registration_service,
        onboarding_repository=onboarding_repository,
    )


@router.callback_query(ProfileVisibilityCallback.filter())
async def profile_visibility_callback(
    callback: types.CallbackQuery,
    callback_data: ProfileVisibilityCallback,
    tg_user: TelegramUser,
    settings: Settings,
    community_profile_repository: PostgresProfileRepository,
    event_registration_service: EventRegistrationService,
    onboarding_repository: PostgresOnboardingRepository,
) -> None:
    await community_profile_repository.decide_visibility(
        user_id=tg_user.tg_id,
        public_profile=callback_data.public_profile,
        source="bot_onboarding",
    )
    if not isinstance(callback.message, types.Message):
        await callback.answer(
            _("Профиль открыт")
            if callback_data.public_profile
            else _("Профиль оставлен закрытым")
        )
        return
    await callback.message.edit_text(
        _(
            "Профиль открыт — теперь тебя смогут найти участники ITAM."
            if callback_data.public_profile
            else "Профиль закрыт. Открыть его можно позже в настройках профиля."
        )
    )
    await callback.answer()
    await _complete_start(
        callback.message,
        target=StartTarget(
            event_id=callback_data.event_id,
            register_event=callback_data.register_event,
        ),
        tg_user=tg_user,
        settings=settings,
        event_registration_service=event_registration_service,
        onboarding_repository=onboarding_repository,
    )


# handle menu via replyKeyboard
@router.message(StateFilter("*"), F.text == "🏠 Главное меню")
async def menu_handler(
    message: types.Message,
    state: FSMContext,
    settings: Settings,
    tg_user: TelegramUser,
    community_profile_repository: PostgresProfileRepository,
    onboarding_repository: PostgresOnboardingRepository,
) -> None:
    await state.clear()
    if not await community_profile_repository.visibility_decided(tg_user.tg_id):
        await _ask_profile_visibility(message)
        return
    onboarding_slug = await onboarding_repository.active_slug_for_user(
        user_id=tg_user.tg_id
    )
    await message.answer(
        text=_(
            "Выбери нужный раздел. Афиша и возможности открываются в ITAM Community."
        ),
        reply_markup=menu_keyboard(
            settings.mini_app_url if settings.mini_app_enabled else None,
            onboarding_url=(
                mini_app_deep_link(
                    settings.mini_app_url,
                    "onboarding",
                    onboarding_slug,
                    source="bot",
                    medium="telegram",
                    campaign=onboarding_slug,
                    content="first_day_route",
                )
                if settings.mini_app_enabled and onboarding_slug
                else None
            ),
        ),
    )


@router.callback_query(
    StateFilter("*"),
    MainMenuCallback.filter(F.next_menu_prefix == "menu"),
)
async def menu_callbacks(
    callback: types.CallbackQuery,
    state: FSMContext,
    settings: Settings,
    tg_user: TelegramUser,
    community_profile_repository: PostgresProfileRepository,
    onboarding_repository: PostgresOnboardingRepository,
) -> None:
    await state.clear()
    if not await community_profile_repository.visibility_decided(tg_user.tg_id):
        if isinstance(callback.message, types.Message):
            await _ask_profile_visibility(callback.message)
        await callback.answer()
        return
    msg_text = _(
        "Выбери нужный раздел. Афиша и возможности открываются в ITAM Community."
    )
    onboarding_slug = await onboarding_repository.active_slug_for_user(
        user_id=tg_user.tg_id
    )
    markup = menu_keyboard(
        settings.mini_app_url if settings.mini_app_enabled else None,
        onboarding_url=(
            mini_app_deep_link(
                settings.mini_app_url,
                "onboarding",
                onboarding_slug,
                source="bot",
                medium="telegram",
                campaign=onboarding_slug,
                content="first_day_route",
            )
            if settings.mini_app_enabled and onboarding_slug
            else None
        ),
    )
    await _edit_callback_message(callback, msg_text, markup)


@router.callback_query(MainMenuCallback.filter(F.next_menu_prefix == "help"))
async def help_callbacks(callback: types.CallbackQuery, settings: Settings) -> None:
    msg_text = _(
        "ITAM Community — афиша и цифровой профиль участника.\n\n"
        "• открытое событие: можно прийти без регистрации;\n"
        "• «Добавить в планы»: включает напоминания;\n"
        "• событие с ограниченными местами: нужна заявка;\n"
        "• чекин: сканируй динамический QR на площадке;\n"
        "• курсы и клубы: подпишись на изменения."
    )
    markup = menu_keyboard(settings.mini_app_url if settings.mini_app_enabled else None)
    await _edit_callback_message(callback, msg_text, markup)


@router.message(Command("help", prefix="/"))
async def help_handler(message: types.Message, settings: Settings) -> None:
    await message.answer(
        _(
            "ITAM Community — афиша, курсы, клубы и чекин.\n\n"
            "Открытое событие не требует регистрации: добавление в планы только "
            "включает напоминание. Для лимитированного события приложение отдельно "
            "покажет необходимость заявки. На площадке открой «Чекин» и отсканируй QR "
            "или отправь его фото сюда в чат. QR быстро обновляется: "
            "сфотографируй текущий код организатора и сразу отправь."
        ),
        reply_markup=menu_keyboard(
            settings.mini_app_url if settings.mini_app_enabled else None
        ),
    )
