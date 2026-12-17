import typing as tp

from aiogram.filters.callback_data import CallbackData

from ..keyboards.menu import ClubsMenuCallback, MainMenuCallback


def get_correct_back_callback(audience: str) -> CallbackData:
    if "club" in audience:
        return ClubsMenuCallback(club=tp.cast(tp.Any, audience))
    return MainMenuCallback(next_menu_prefix="ITAM")
