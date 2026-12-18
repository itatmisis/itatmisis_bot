from __future__ import annotations

import asyncio
from contextvars import ContextVar
import logging
import time
from collections.abc import Awaitable, Callable
from typing import Any

from aiogram import BaseMiddleware, types

from bot.middlewares.analytics import classify_bot_update
from utils.observability import correlation_scope, error_fields, safe_label


log = logging.getLogger(__name__)

_KNOWN_COMMANDS = {"start", "help", "cancel", "set_mentorship_thread"}
_KNOWN_CALLBACK_PREFIXES = {
    "add_admin",
    "alumni_status",
    "broadcast",
    "club_subscription",
    "clubs",
    "coworking",
    "coworking_status",
    "coworking_subscription",
    "digest",
    "itam",
    "menu",
    "mentor_request",
    "mentor_status",
    "pd",
    "pf_mj",
    "profile",
    "profile_admin",
    "profile_visibility",
}


def _update_labels(update: types.Update) -> tuple[str, str]:
    classified = classify_bot_update(update)
    if update.callback_query is not None:
        update_kind = "callback_query"
        raw_prefix = (update.callback_query.data or "").partition(":")[0].lower()
        action = raw_prefix if raw_prefix in _KNOWN_CALLBACK_PREFIXES else "callback"
    elif update.message is not None:
        update_kind = "message"
        classified_action = classified[1] if classified is not None else "message"
        action = (
            classified_action
            if classified_action in _KNOWN_COMMANDS
            else (
                safe_label(str(update.message.content_type).lower())
                if not (update.message.text or "").startswith("/")
                else "command"
            )
        )
    elif update.edited_message is not None:
        update_kind = "edited_message"
        action = safe_label(str(update.edited_message.content_type).lower())
    else:
        try:
            update_kind = str(update.event_type)
        except Exception:
            update_kind = "unknown"
        action = update_kind
    return safe_label(update_kind), safe_label(action)


class BotObservabilityMiddleware(BaseMiddleware):
    """Emit one privacy-safe lifecycle trace for every Telegram update."""

    async def __call__(
        self,
        handler: Callable[[types.TelegramObject, dict[str, Any]], Awaitable[Any]],
        event: types.TelegramObject,
        data: dict[str, Any],
    ) -> Any:
        if not isinstance(event, types.Update):
            return await handler(event, data)

        update_kind, action = _update_labels(event)
        started_at = time.monotonic()
        with correlation_scope("upd") as correlation_id:
            data["observability_correlation_id"] = correlation_id
            error_token = _handled_update_error.set(None)
            log.info(
                "event=bot_update stage=start update_kind=%s action=%s",
                update_kind,
                action,
            )
            try:
                result = await handler(event, data)
            except asyncio.CancelledError:
                duration_ms = max(0, round((time.monotonic() - started_at) * 1000))
                log.warning(
                    "event=bot_update stage=finish outcome=cancelled "
                    "update_kind=%s action=%s duration_ms=%s",
                    update_kind,
                    action,
                    duration_ms,
                )
                raise
            except Exception as error:
                duration_ms = max(0, round((time.monotonic() - started_at) * 1000))
                error_type, location = error_fields(error)
                log.error(
                    "event=bot_update stage=finish outcome=failure "
                    "update_kind=%s action=%s duration_ms=%s "
                    "error_type=%s error_location=%s",
                    update_kind,
                    action,
                    duration_ms,
                    error_type,
                    location,
                )
                raise
            else:
                duration_ms = max(0, round((time.monotonic() - started_at) * 1000))
                handled_error = _handled_update_error.get()
                if handled_error is not None:
                    error_type, location = error_fields(handled_error)
                    log.error(
                        "event=bot_update stage=finish outcome=failure "
                        "update_kind=%s action=%s duration_ms=%s "
                        "error_type=%s error_location=%s",
                        update_kind,
                        action,
                        duration_ms,
                        error_type,
                        location,
                    )
                else:
                    log.info(
                        "event=bot_update stage=finish outcome=success "
                        "update_kind=%s action=%s duration_ms=%s",
                        update_kind,
                        action,
                        duration_ms,
                    )
                return result
            finally:
                _handled_update_error.reset(error_token)


_handled_update_error: ContextVar[Exception | None] = ContextVar(
    "bot_handled_update_error", default=None
)


async def mark_update_error_handled(event: types.ErrorEvent) -> bool:
    """Record handler exceptions for observability without leaking raw tracebacks."""
    _handled_update_error.set(event.exception)
    return True
