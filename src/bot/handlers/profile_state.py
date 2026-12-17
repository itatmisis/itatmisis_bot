from __future__ import annotations

from aiogram.fsm.context import FSMContext

from repositories.users.models import TelegramUser
from services.profile import ProfileService


PROFILE_DRAFT_KEY = "profile_draft"


async def get_profile_draft(state: FSMContext, tg_user: TelegramUser) -> TelegramUser:
    raw_draft = (await state.get_data()).get(PROFILE_DRAFT_KEY)
    if raw_draft is None:
        draft = tg_user.model_copy(deep=True)
        await state.update_data(**{PROFILE_DRAFT_KEY: draft.model_dump(mode="json")})
        return draft
    return TelegramUser.model_validate(raw_draft)


async def update_profile_draft(
    state: FSMContext,
    tg_user: TelegramUser,
    field: str,
    value: object,
) -> TelegramUser:
    draft = await get_profile_draft(state, tg_user)
    if field not in type(draft.profile).model_fields:
        raise ValueError(f"Unknown profile field: {field}")
    setattr(draft.profile, field, value)
    await state.update_data(**{PROFILE_DRAFT_KEY: draft.model_dump(mode="json")})
    return draft


async def save_profile_draft(
    profile_service: ProfileService,
    tg_user: TelegramUser,
    state: FSMContext,
) -> TelegramUser:
    raw_draft = (await state.get_data()).get(PROFILE_DRAFT_KEY)
    if raw_draft is None:
        return tg_user
    draft = TelegramUser.model_validate(raw_draft)
    await profile_service.save(draft)
    await state.clear()
    return draft
