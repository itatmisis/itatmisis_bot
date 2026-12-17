from aiogram import Bot
from aiogram import exceptions
from aiogram.types import ReplyMarkupUnion
import typing as tp
import asyncio
import logging
from time import monotonic

from utils.observability import error_fields

log = logging.getLogger(__name__)


async def send_message(
    bot: Bot,
    user_id: int,
    text: str,
    disable_notification: bool = False,
    *,
    reply_markup: ReplyMarkupUnion | None = None,
) -> bool:
    """
    Safe messages sender

    :param bot:
    :param user_id:
    :param text:
    :param disable_notification:
    :return:
    """
    try:
        await bot.send_message(
            user_id,
            text,
            disable_notification=disable_notification,
            reply_markup=reply_markup,
        )
    except (exceptions.TelegramAPIError, exceptions.AiogramError) as error:
        error_type, location = error_fields(error)
        log.warning(
            "event=telegram_delivery outcome=failure "
            "error_type=%s error_location=%s",
            error_type,
            location,
        )
    else:
        return True
    return False


async def send_broadcast(
    bot: Bot, message: str, users: tp.List[int], disable_notification: bool = False
) -> None:
    started_at = monotonic()
    count = 0
    try:
        for user_id in users:
            if await send_message(bot, user_id, message, disable_notification):
                count += 1
            await asyncio.sleep(
                0.05
            )  # 20 messages per second (Limit: 30 messages per second)
    finally:
        log.info(
            "event=legacy_broadcast outcome=%s sent_count=%s failed_count=%s "
            "duration_ms=%s",
            "success" if count == len(users) else "completed_with_errors",
            count,
            len(users) - count,
            max(0, round((monotonic() - started_at) * 1000)),
        )
