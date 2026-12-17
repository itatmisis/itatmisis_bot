from __future__ import annotations

from typing import Any

from aiogram.filters import BaseFilter
from aiogram.fsm.context import FSMContext

from repositories.subscriptions import CLUB_SUBSCRIPTION_COLUMNS
from repositories.users.models import TelegramUser


def has_admin_right(user: TelegramUser, right: str) -> bool:
    return user.is_admin and right in user.admin_rights.right_model.values()


def required_right_for_audience(audience: str) -> str | None:
    if audience == "all":
        return "itam_broadcast"
    if audience == "coworking":
        return "coworking"
    if audience in CLUB_SUBSCRIPTION_COLUMNS:
        return audience
    return None


class AdminRightFilter(BaseFilter):
    def __init__(self, right: str) -> None:
        self.right = right

    async def __call__(self, event: Any, tg_user: TelegramUser) -> bool:
        return has_admin_right(tg_user, self.right)


class BroadcastAccessFilter(BaseFilter):
    """Authorize broadcast callbacks and FSM messages from their audience."""

    async def __call__(
        self,
        event: Any,
        tg_user: TelegramUser,
        callback_data: Any | None = None,
        state: FSMContext | None = None,
    ) -> bool:
        audience = getattr(callback_data, "auditory", None)
        if audience is None and state is not None:
            audience = (await state.get_data()).get("auditory")
        if not isinstance(audience, str):
            return False
        required_right = required_right_for_audience(audience)
        return required_right is not None and has_admin_right(tg_user, required_right)
