"""Opt-in Bot API relay and privacy-safe polling health instrumentation."""

from __future__ import annotations

import asyncio
import logging
import time
from typing import Any
from urllib.parse import urlsplit

from aiogram import Bot
from aiogram.client.session.aiohttp import AiohttpSession
from aiogram.client.session.middlewares.base import NextRequestMiddlewareType
from aiogram.client.telegram import TelegramAPIServer
from aiogram.methods import GetUpdates, TelegramMethod

from utils.observability import error_fields
from utils.worker_heartbeat import WorkerHeartbeat


log = logging.getLogger(__name__)


class TelegramPollingHeartbeatMiddleware:
    """Prove successful long-poll requests and expose safe retry diagnostics."""

    def __init__(self, heartbeat: WorkerHeartbeat | None = None) -> None:
        self.heartbeat = heartbeat or WorkerHeartbeat("polling")
        self._consecutive_failures = 0

    async def __call__(
        self,
        make_request: NextRequestMiddlewareType[Any],
        bot: Bot,
        method: TelegramMethod[Any],
    ) -> Any:
        if not isinstance(method, GetUpdates):
            return await make_request(bot, method)

        started_at = time.monotonic()
        try:
            result = await make_request(bot, method)
        except asyncio.CancelledError:
            raise
        except Exception as error:
            self._consecutive_failures += 1
            error_type, location = error_fields(error)
            duration_ms = max(0, round((time.monotonic() - started_at) * 1000))
            log.warning(
                "event=telegram_poll stage=request outcome=retry "
                "failure_count=%s duration_ms=%s error_type=%s error_location=%s",
                self._consecutive_failures,
                duration_ms,
                error_type,
                location,
            )
            raise

        self.heartbeat.beat()
        if self._consecutive_failures:
            log.info(
                "event=telegram_poll stage=request outcome=recovered "
                "failure_count=%s",
                self._consecutive_failures,
            )
            self._consecutive_failures = 0
        return result


class TelegramProxySession(AiohttpSession):
    def __init__(self, origin: str, secret: str) -> None:
        parsed = urlsplit(origin)
        if (
            parsed.scheme != "https" or not parsed.hostname
            or parsed.username or parsed.password or parsed.query or parsed.fragment
            or parsed.path not in ("", "/") or not secret
        ):
            raise ValueError("Telegram proxy requires an HTTPS origin and a secret")
        self._proxy_origin = origin.rstrip("/")
        self._proxy_secret = secret
        super().__init__(api=TelegramAPIServer(
            base=f"{self._proxy_origin}/api/{{method}}",
            file=f"{self._proxy_origin}/file/{{path}}",
        ))

    async def create_session(self):
        session = await super().create_session()
        session.headers["Authorization"] = f"Bearer {self._proxy_secret}"
        return session

    async def stream_content(self, url, **kwargs):
        # URLInputFile can download from third-party origins. Never send the
        # proxy credential with those requests, including lookalike domains.
        parsed = urlsplit(url)
        if f"{parsed.scheme}://{parsed.netloc}" != self._proxy_origin:
            async with AiohttpSession() as direct:
                async for chunk in direct.stream_content(url, **kwargs):
                    yield chunk
            return
        async for chunk in super().stream_content(url, **kwargs):
            yield chunk


def telegram_session(settings):
    origin = settings.telegram_api_proxy_url
    secret = settings.telegram_api_proxy_secret.get_secret_value()
    relay_port = getattr(settings, "telegram_api_relay_port", None)
    if relay_port is not None:
        # Docker resolves the Telegram hostname to the host TLS relay.
        api = TelegramAPIServer.from_base(f"https://api.telegram.org:{relay_port}")
        session = AiohttpSession(api=api)
    elif not origin and not secret:
        session = AiohttpSession()
    else:
        session = TelegramProxySession(origin, secret)
    session.middleware(TelegramPollingHeartbeatMiddleware())
    return session
