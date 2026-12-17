from html import escape

from aiogram.utils.i18n import gettext as _

from repositories.users.models import TelegramUser
from services.authorization import has_admin_right


def has_profile_admin_right(user: TelegramUser) -> bool:
    return has_admin_right(user, "profiles")


def _profile_details(user: TelegramUser, *, editing: bool) -> str:
    if not user.profile:
        return _("Профиль не заполнен(\nЧто ты хочешь отредактировать?")
    profile = user.profile
    heading = _("Что ты хочешь отредактировать?") if editing else _("<b>⚙️ Профиль</b>")
    return _(
        "{heading}\n\n<b>Имя в профиле:</b>\n{public_name}\n"
        "<b>ФИО — только для организаторов:</b>\n{fio}\n<b>Почта:</b>\n{email}\n"
        "<b>Учебная группа:</b>\n{group}\n<b>Ссылка на портфолио:</b>\n"
        "{portfolio}\n<b>Направления разработки:</b>\n{majors}\n"
        "<b>Навыки/Стэк технолгий:</b>\n{skills}\n"
        "<b>Ссылки на соц. сети:</b>\n{links}\n"
        "<b>Готовность стать ментором:</b>\n{mentor}\n"
        "<b>Компания:</b>\n{company}\n"
        "<b>Статус участника:</b>\n{participant_status}"
    ).format(
        heading=heading,
        public_name=escape(profile.public_name or " ".join(
            part for part in [user.first_name, user.last_name] if part
        )),
        fio=escape(profile.fio or _("Не указано")),
        email=profile.email or _("Не указано"),
        group=profile.educational_group or _("Не указано"),
        portfolio=profile.portfolio_link or _("Не указано"),
        majors=", ".join(profile.majors) if profile.majors else _("Не указано"),
        skills=", ".join(profile.skills) if profile.skills else _("Не указано"),
        links=", ".join(profile.external_links)
        if profile.external_links
        else _("Не указано"),
        mentor=_("Yes") if profile.mentor_status else _("No"),
        company=profile.company or _("Не указано"),
        participant_status=_("Выпускник") if profile.is_alumni else _("Студент"),
    )


def editing_text(user: TelegramUser) -> str:
    return _profile_details(user, editing=True)


def profile_text(user: TelegramUser) -> str:
    return _profile_details(user, editing=False) + "\n\n"
