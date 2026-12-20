import typing as tp
from aiogram import types

from aiogram.filters.callback_data import CallbackData
from aiogram.utils.keyboard import InlineKeyboardBuilder, ReplyKeyboardBuilder
from aiogram.utils.i18n import gettext as _

from community.consents import PERSONAL_DATA_CONSENT_URL

COWORKING_ACTIONS = tp.Literal[
    "info", "status", "subscribe", "unsubscribe", "admin_menu"
]

AVALIABLE_MENUS = tp.Literal["menu", "coworking", "profile", "help", "clubs", "ITAM"]

AVALIABLE_CLUBS = tp.Literal[
    "hack_club", "design_club", "gamedev_club", "ai_club", "robot_club", "acm_club"
]


class MainMenuCallback(CallbackData, prefix="menu"):
    next_menu_prefix: AVALIABLE_MENUS = "menu"


class CoworkingMenuCallback(CallbackData, prefix="coworking"):
    action: COWORKING_ACTIONS


class SubscriptionCallback(CallbackData, prefix="coworking_subscription"):
    subscribed: bool


class ClubsMenuCallback(CallbackData, prefix="clubs"):
    club: AVALIABLE_CLUBS


class ProfileVisibilityCallback(CallbackData, prefix="profile_visibility"):
    public_profile: bool
    event_id: int = 0
    register_event: bool = False


class PersonalDataConsentCallback(CallbackData, prefix="pd"):
    action: tp.Literal["toggle", "submit"]
    checked: bool = False
    start_payload: str = ""


def base_menu_reply_key() -> types.ReplyKeyboardMarkup:
    button = types.KeyboardButton(text="🏠 Главное меню")
    return types.ReplyKeyboardMarkup(resize_keyboard=True, keyboard=[[button]])


def menu_keyboard(
    mini_app_url: str | None = None,
    *,
    onboarding_url: str | None = None,
) -> types.InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    if onboarding_url:
        builder.row(
            types.InlineKeyboardButton(
                text=_("🎒 Пройти маршрут первого дня"),
                web_app=types.WebAppInfo(url=onboarding_url),
            )
        )
    if mini_app_url:
        builder.row(
            types.InlineKeyboardButton(
                text=_("🏆 Мои достижения"),
                web_app=types.WebAppInfo(url=mini_app_url.rstrip('/') + '/?credit=1'),
            )
        )
        builder.row(
            types.InlineKeyboardButton(
                text=_("✨ Открыть ITAM Community"),
                web_app=types.WebAppInfo(url=mini_app_url),
            )
        )
    builder.row(
        types.InlineKeyboardButton(
            text=_("👥 Коворкинг"),
            callback_data=MainMenuCallback(next_menu_prefix="coworking").pack(),
        ),
    )
    if mini_app_url is None:
        builder.row(
            types.InlineKeyboardButton(
                text=_("🤍 ITAM"),
                callback_data=MainMenuCallback(next_menu_prefix="ITAM").pack(),
            ),
        )
        builder.row(
            types.InlineKeyboardButton(
                text=_("🏢 Клубы"),
                callback_data=MainMenuCallback(next_menu_prefix="clubs").pack(),
            ),
        )
    # builder.row(
    #     types.InlineKeyboardButton(
    #         text=_("🆘 Что это такое?"),
    #         callback_data=MainMenuCallback(next_menu_prefix="help").pack(),
    #     ),
    # )

    return builder.as_markup()


def profile_visibility_keyboard(
    *, event_id: int = 0, register_event: bool = False
) -> types.InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    builder.row(
        types.InlineKeyboardButton(
            text=_("Открыть профиль"),
            callback_data=ProfileVisibilityCallback(
                public_profile=True,
                event_id=event_id,
                register_event=register_event,
            ).pack(),
        )
    )
    builder.row(
        types.InlineKeyboardButton(
            text=_("Оставить профиль закрытым"),
            callback_data=ProfileVisibilityCallback(
                public_profile=False,
                event_id=event_id,
                register_event=register_event,
            ).pack(),
        )
    )
    return builder.as_markup()


def personal_data_consent_keyboard(
    *,
    checked: bool = False,
    start_payload: str = "",
    translate: tp.Callable[[str], str] | None = None,
) -> types.InlineKeyboardMarkup:
    # The consent gate runs before user persistence and the locale middleware.
    # It supplies an identity translator so the legal prompt remains available
    # even when no aiogram i18n context exists yet. Handlers use the active
    # locale by keeping the default below.
    tr = translate or _
    builder = InlineKeyboardBuilder()
    builder.row(
        types.InlineKeyboardButton(
            text=tr("Документ о персональных данных"),
            url=PERSONAL_DATA_CONSENT_URL,
        )
    )
    builder.row(
        types.InlineKeyboardButton(
            text=tr(
                "✅ Согласие подтверждено" if checked else "👍 Даю согласие"
            ),
            callback_data=PersonalDataConsentCallback(
                action="toggle",
                checked=checked,
                start_payload=start_payload,
            ).pack(),
        )
    )
    builder.row(
        types.InlineKeyboardButton(
            text=tr("Продолжить"),
            callback_data=PersonalDataConsentCallback(
                action="submit",
                checked=checked,
                start_payload=start_payload,
            ).pack(),
        )
    )
    return builder.as_markup()


def coworking_menu_keyboard(
    is_admin: bool, subscribed: bool, in_status: bool = False
) -> types.InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    if in_status:
        builder.row(
            types.InlineKeyboardButton(
                text=_("ℹ️ О коворкинге"),
                callback_data=MainMenuCallback(next_menu_prefix="coworking").pack(),
            ),
        )
    else:
        builder.row(
            types.InlineKeyboardButton(
                text=_("📝 Статус"),
                callback_data=CoworkingMenuCallback(action="status").pack(),
            ),
        )
    if subscribed:
        builder.row(
            types.InlineKeyboardButton(
                text=_("Отписаться"),
                callback_data=SubscriptionCallback(subscribed=True).pack(),
            )
        )
    else:
        builder.row(
            types.InlineKeyboardButton(
                text=_("Подписаться"),
                callback_data=SubscriptionCallback(subscribed=False).pack(),
            )
        )
    builder.row(
        types.InlineKeyboardButton(
            text=_("↩️ Назад"),
            callback_data=MainMenuCallback(next_menu_prefix="menu").pack(),
        )
    )
    return builder.as_markup()


def clubs_menu_keyboard() -> types.InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    builder.row(
        types.InlineKeyboardButton(
            text=_("🖥️ Хакатон клуб"),
            callback_data=ClubsMenuCallback(club="hack_club").pack(),
        ),
        types.InlineKeyboardButton(
            text=_("🎨 Design клуб"),
            callback_data=ClubsMenuCallback(club="design_club").pack(),
        ),
    )
    builder.row(
        types.InlineKeyboardButton(
            text=_("🎮 Gamedev клуб"),
            callback_data=ClubsMenuCallback(club="gamedev_club").pack(),
        ),
        types.InlineKeyboardButton(
            text=_("🧠 AI Knowledge клуб"),
            callback_data=ClubsMenuCallback(club="ai_club").pack(),
        ),
    )
    builder.row(
        types.InlineKeyboardButton(
            text=_("🤖 Клуб робототехники"),
            callback_data=ClubsMenuCallback(club="robot_club").pack(),
        ),
        types.InlineKeyboardButton(
            text=_("🏆 Клуб ACM MISIS"),
            callback_data=ClubsMenuCallback(club="acm_club").pack(),
        ),
    )
    builder.row(
        types.InlineKeyboardButton(
            text=_("↩️ Назад"),
            callback_data=MainMenuCallback(next_menu_prefix="menu").pack(),
        )
    )

    return builder.as_markup()
