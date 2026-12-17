import asyncio
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from pydantic import SecretStr

from bot.telegram_session import TelegramProxySession, telegram_session


def test_default_remains_direct():
    settings = SimpleNamespace(telegram_api_proxy_url="", telegram_api_proxy_secret=SecretStr(""))
    assert "api.telegram.org" in telegram_session(settings).api.api_url("123:token", "getMe")


@pytest.mark.parametrize("url,secret", [("http://proxy.test", "s"), ("https://u:p@proxy.test", "s"), ("https://proxy.test/path", "s"), ("https://proxy.test?key=x", "s"), ("", "s"), ("https://proxy.test", "")])
def test_invalid_proxy_config_fails_closed(url, secret):
    with pytest.raises(ValueError):
        TelegramProxySession(url, secret)


def test_api_and_file_urls_never_include_bot_token():
    session = TelegramProxySession("https://proxy.test/", "secret")
    assert session.api.api_url("123:token", "getMe") == "https://proxy.test/api/getMe"
    assert session.api.file_url("123:token", "photos/file.jpg") == "https://proxy.test/file/photos/file.jpg"


def test_auth_header_added_to_session():
    async def check():
        async with TelegramProxySession("https://proxy.test", "secret") as relay:
            session = await relay.create_session()
            assert session.headers["Authorization"] == "Bearer secret"
    asyncio.run(check())


def test_external_download_uses_separate_unauthenticated_session():
    async def check():
        relay = TelegramProxySession("https://proxy.test", "secret")
        seen = []
        async def stream(self, url, **kwargs):
            seen.append(self)
            yield b"file"
        with patch("aiogram.client.session.aiohttp.AiohttpSession.stream_content", stream):
            for url in ["https://outside.test/file", "https://proxy.test.evil/file"]:
                assert [chunk async for chunk in relay.stream_content(url)] == [b"file"]
        assert all(session is not relay for session in seen)
        assert all("Authorization" not in session._session.headers for session in seen)
    asyncio.run(check())
