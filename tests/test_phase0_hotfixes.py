from __future__ import annotations

import logging
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from aiogram import types

from bot.middlewares.locale import Localization
from bot.middlewares.observability import (
    BotObservabilityMiddleware,
    mark_update_error_handled,
)
from community.notifications import CommunityNotificationService
from web.rate_limit import request_identity


def test_p0_1_request_identity_resolves_client_ip_behind_docker_bridge() -> None:
    request = SimpleNamespace(
        client=SimpleNamespace(host="172.18.0.1"),
        headers={"x-forwarded-for": "1.2.3.4, 203.0.113.42"},
    )
    trusted = ["127.0.0.0/8", "::1/128", "172.16.0.0/12"]
    assert request_identity(request, trusted) == "ip:203.0.113.42"


@pytest.mark.asyncio
async def test_p0_2_observability_logs_failure_when_error_handler_swallows(
    caplog: pytest.LogCaptureFixture,
) -> None:
    middleware = BotObservabilityMiddleware()
    update = types.Update(update_id=4242)

    async def failing_handler(event: types.TelegramObject, data: dict) -> bool:
        err = RuntimeError("simulated handler crash")
        return await mark_update_error_handled(
            types.ErrorEvent(update=update, exception=err)
        )

    with caplog.at_level(logging.INFO, logger="bot.observability"):
        result = await middleware(failing_handler, update, {})

    assert result is True
    messages = [record.getMessage() for record in caplog.records]
    assert any("outcome=failure" in msg and "error_type=RuntimeError" in msg for msg in messages)
    assert not any("outcome=success" in msg for msg in messages)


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
