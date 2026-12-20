from __future__ import annotations

from datetime import datetime, timezone
import logging
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock

import pytest
from aiogram import Bot, Dispatcher, types
from aiogram.fsm.storage.base import BaseStorage, StateType, StorageKey

from bot.middlewares.locale import Localization
from bot.middlewares.observability import (
    BotObservabilityMiddleware,
    mark_update_error_handled,
)
from community.notifications import CommunityNotificationService
from web.rate_limit import request_identity


class _BrokenFsmStorage(BaseStorage):
    """Simulates a Redis outage during aiogram's built-in FSMContextMiddleware."""

    async def set_state(self, key: StorageKey, state: StateType = None) -> None:
        raise ConnectionError("redis unreachable")

    async def get_state(self, key: StorageKey) -> str | None:
        raise ConnectionError("redis unreachable")

    async def set_data(self, key: StorageKey, data: dict[str, Any]) -> None:
        raise ConnectionError("redis unreachable")

    async def get_data(self, key: StorageKey) -> dict[str, Any]:
        raise ConnectionError("redis unreachable")

    async def close(self) -> None:
        return None


def _text_update(update_id: int, text: str = "/start") -> types.Update:
    return types.Update(
        update_id=update_id,
        message=types.Message(
            message_id=update_id,
            date=datetime.now(timezone.utc),
            chat=types.Chat(id=42, type="private"),
            from_user=types.User(id=42, is_bot=False, first_name="Ada"),
            text=text,
        ),
    )


def test_p0_1_request_identity_resolves_client_ip_behind_docker_bridge() -> None:
    request = SimpleNamespace(
        client=SimpleNamespace(host="172.18.0.1"),
        headers={"x-forwarded-for": "1.2.3.4, 203.0.113.42"},
    )
    trusted = ["127.0.0.0/8", "::1/128", "172.16.0.0/12"]
    assert request_identity(request, trusted) == "ip:203.0.113.42"


@pytest.mark.asyncio
async def test_p0_2_observability_logs_error_when_fsm_storage_fails_in_real_dispatcher(
    caplog: pytest.LogCaptureFixture,
) -> None:
    dp = Dispatcher(storage=_BrokenFsmStorage())
    dp.update.outer_middleware(BotObservabilityMiddleware())
    dp.errors.register(mark_update_error_handled)

    @dp.message()
    async def unreachable_handler(message: types.Message) -> None:
        raise AssertionError("handler should not run when FSM storage fails")

    bot = Bot("123456:TEST_TOKEN_FOR_LOCAL_ROUTING")
    try:
        with caplog.at_level(logging.INFO, logger="bot.middlewares.observability"):
            result = await dp.feed_update(bot, _text_update(4242, "/start"))
    finally:
        await bot.session.close()
        await dp.storage.close()

    assert result is True
    error_records = [
        record
        for record in caplog.records
        if record.name == "bot.middlewares.observability"
        and record.levelno == logging.ERROR
    ]
    assert len(error_records) == 1
    assert "outcome=failure" in error_records[0].getMessage()
    assert "error_type=ConnectionError" in error_records[0].getMessage()
    assert not any(
        "outcome=success" in record.getMessage() for record in caplog.records
    )


@pytest.mark.asyncio
async def test_p0_2_observability_logs_handler_crash_once_without_duplicate(
    caplog: pytest.LogCaptureFixture,
) -> None:
    dp = Dispatcher()
    dp.update.outer_middleware(BotObservabilityMiddleware())
    dp.errors.register(mark_update_error_handled)

    @dp.message()
    async def crashing_handler(message: types.Message) -> None:
        raise RuntimeError("simulated handler crash")

    bot = Bot("123456:TEST_TOKEN_FOR_LOCAL_ROUTING")
    try:
        with caplog.at_level(logging.INFO, logger="bot.middlewares.observability"):
            result = await dp.feed_update(bot, _text_update(4243, "/help"))
    finally:
        await bot.session.close()
        await dp.storage.close()

    assert result is True
    error_records = [
        record
        for record in caplog.records
        if record.name == "bot.middlewares.observability"
        and record.levelno == logging.ERROR
    ]
    assert len(error_records) == 1
    assert "outcome=failure" in error_records[0].getMessage()
    assert "error_type=RuntimeError" in error_records[0].getMessage()
    assert not any(
        "outcome=success" in record.getMessage() for record in caplog.records
    )


@pytest.mark.asyncio
@pytest.mark.parametrize("lang", ["en", "en-US", "de", "", None])
async def test_h05_locale_falls_back_to_ru_for_untranslated_locales(lang: str | None) -> None:
    middleware = Localization.__new__(Localization)
    user = SimpleNamespace(language_code=lang)
    resolved = await middleware.get_locale(types.Update(update_id=1), {"tg_user": user})
    assert resolved == "ru"


@pytest.mark.asyncio
async def test_h06_rejection_notification_uses_newline_instead_of_br() -> None:
    queue = SimpleNamespace(enqueue=AsyncMock())
    repo = SimpleNamespace(
        get_application_recipients=AsyncMock(return_value=[123456]),
        get_event_title=AsyncMock(return_value="Хакатон МИСИС"),
    )
    service = CommunityNotificationService(
        repository=repo,
        queue=queue,
        mini_app_url="https://itatmisis.ru/community/app/",
    )
    await service.notify_application_status(
        application_id=501,
        event_id=77,
        application_status="rejected",
        actor_id=999,
        decision_message="Первая строка <tag>\nВторая строка",
    )
    queue.enqueue.assert_awaited_once()
    sent_message = queue.enqueue.await_args.kwargs["message"]
    assert "<br>" not in sent_message
    assert "Первая строка &lt;tag&gt;\nВторая строка" in sent_message
