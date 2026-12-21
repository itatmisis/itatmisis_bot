from __future__ import annotations

import asyncio
import logging
import re
import time
from collections.abc import Awaitable, Callable
from typing import Any

from aiogram import BaseMiddleware, types

from community.tracking import (
    ACLOGIN_ACTION_PREFIX,
    REDACTED_ACLOGIN_ACTION,
    TRACKED_BOT_COMMANDS,
    AnalyticsEventCreate,
    canonical_button_action,
)
from repositories.community.tracking import PostgresTrackingRepository
from utils.observability import error_fields


logger = logging.getLogger(__name__)
_UNSAFE = re.compile(r"[^a-z0-9_.:-]+")
_IDENTIFIER = re.compile(r"(?<![a-z0-9])(?:[0-9]+|[a-f0-9]{8,})(?![a-z0-9])")


def normalize_bot_action(value: str) -> str:
    """Return a low-cardinality callback/command code without entity identifiers."""
    normalized = value.strip().lower().lstrip("/")
    if normalized.startswith(ACLOGIN_ACTION_PREFIX):
        return REDACTED_ACLOGIN_ACTION
    normalized = canonical_button_action(normalized).split("@", 1)[0]
    normalized = _IDENTIFIER.sub("id", normalized)
    normalized = _UNSAFE.sub("_", normalized)
    parts = [part for part in normalized.split(":") if part][:4]
    return ":".join(parts)[:64] or "unknown"


def classify_bot_update(
    update: types.Update,
    *,
    bot_username: str = "",
    has_active_state: bool = False,
) -> tuple[str, str, str | None] | None:
    if update.callback_query is not None:
        callback_data = update.callback_query.data
        return (
            "bot_button_clicked",
            normalize_bot_action(callback_data) if callback_data else "unknown",
            None,
        )
    message = update.message or update.edited_message
    if message is None:
        return None
    text = message.text or message.caption or ""
    if text.startswith("/"):
        # Match the raw command before lossy callback normalization. Never keep
        # arguments, usernames or an arbitrary command as an analytics dimension.
        action, at, mention = text.split(maxsplit=1)[0][1:].lower().partition("@")
        if action not in TRACKED_BOT_COMMANDS:
            return None
        if at and (not mention or mention != bot_username.lstrip("@").lower()):
            return None
        # In a shared chat, a bare /cancel without an ITAM flow is ambiguous.
        if (
            action == "cancel" and message.chat.type != "private"
            and not at and not has_active_state
        ):
            return None
        return (
            "bot_started" if action == "start" else "bot_command_used",
            action,
            None,
        )
    content_type = str(message.content_type).lower()
    return "bot_message_received", normalize_bot_action(content_type), content_type


class BotAnalyticsMiddleware(BaseMiddleware):
    def __init__(
        self,
        repository: PostgresTrackingRepository,
        *,
        bot_username: str = "",
        track_outcomes: bool = False,
    ) -> None:
        self.repository = repository
        self.bot_username = bot_username
        self.track_outcomes = track_outcomes

    async def __call__(
        self,
        handler: Callable[[types.TelegramObject, dict[str, Any]], Awaitable[Any]],
        event: types.TelegramObject,
        data: dict[str, Any],
    ) -> Any:
        if data.get("skip_bot_analytics"):
            return await handler(event, data)
        if not isinstance(event, types.Update):
            return await handler(event, data)
        user: types.User | None = data.get("event_from_user")
        classified = classify_bot_update(
            event, bot_username=self.bot_username, has_active_state=bool(data.get("raw_state"))
        )
        if user is None or classified is None:
            return await handler(event, data)

        outcomes: list[tuple[int, AnalyticsEventCreate]] = []
        if self.track_outcomes:
            def enqueue(user_id: int, record: AnalyticsEventCreate) -> None:
                outcomes.append((user_id, record))
            data["track_outcome"] = enqueue

        started_at = time.monotonic()
        succeeded = False
        try:
            result = await handler(event, data)
            succeeded = True
            return result
        finally:
            latency_ms = max(0, round((time.monotonic() - started_at) * 1000))
            # One bounded list per update. No detached tasks, extra Telegram
            # requests or duplicate telegram_update_id on these product events.
            for user_id, outcome in outcomes:
                await self.repository.record_outcome(user_id, outcome)
            event_name, action, content_type = classified
            properties: dict[str, Any] = {
                "result": "success" if succeeded else "failure",
                "latency_ms": latency_ms,
            }
            if content_type:
                properties["content_type"] = normalize_bot_action(content_type)
            try:
                async with asyncio.timeout(2):
                    await self.repository.record(
                        user_id=user.id,
                        event=AnalyticsEventCreate(
                            event_name=event_name,
                            surface="bot",
                            action=action,
                            telegram_update_id=event.update_id,
                            source="telegram",
                            medium="bot",
                            properties=properties,
                        ),
                    )
            except Exception as error:
                error_type, location = error_fields(error)
                logger.warning(
                    "event=bot_analytics stage=write outcome=failure "
                    "error_type=%s error_location=%s",
                    error_type,
                    location,
                )
