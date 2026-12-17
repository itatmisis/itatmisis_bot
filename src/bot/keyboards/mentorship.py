from __future__ import annotations

from aiogram import types
from aiogram.filters.callback_data import CallbackData
from aiogram.utils.keyboard import InlineKeyboardBuilder


class MentorshipDecisionCallback(CallbackData, prefix="mentor_request"):
    request_id: int
    decision: str


def mentorship_decision_keyboard(request_id: int) -> types.InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    builder.button(
        text="✅ Принять запрос",
        callback_data=MentorshipDecisionCallback(
            request_id=request_id,
            decision="accepted",
        ),
    )
    builder.button(
        text="Отклонить",
        callback_data=MentorshipDecisionCallback(
            request_id=request_id,
            decision="rejected",
        ),
    )
    builder.adjust(1)
    return builder.as_markup()
