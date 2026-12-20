from __future__ import annotations

import hashlib
import hmac
import json
import unittest
from datetime import UTC, datetime
from urllib.parse import urlencode

from community.auth import (
    TelegramInitDataError,
    TelegramInitDataValidator,
    WebAuthService,
)
from community.models import AuthenticatedUser, TelegramIdentity


BOT_TOKEN = "123456:TEST_TOKEN"


def make_init_data(
    user: dict[str, object],
    auth_date: datetime,
    *,
    token: str = BOT_TOKEN,
) -> str:
    values = {
        "auth_date": str(int(auth_date.timestamp())),
        "query_id": "AAExample",
        "user": json.dumps(user, separators=(",", ":"), ensure_ascii=False),
    }
    check_string = "\n".join(f"{key}={value}" for key, value in sorted(values.items()))
    secret = hmac.new(b"WebAppData", token.encode(), hashlib.sha256).digest()
    values["hash"] = hmac.new(
        secret,
        check_string.encode(),
        hashlib.sha256,
    ).hexdigest()
    return urlencode(values)


class FakeAuthRepository:
    def __init__(self) -> None:
        self.identities: dict[int, TelegramIdentity] = {}
        self.sessions: dict[str, tuple[int, datetime]] = {}

    async def create_authenticated_session(
        self,
        *,
        identity: TelegramIdentity,
        token_hash: str,
        expires_at: datetime,
        now: datetime,
        ensure_owner: bool = False,
    ) -> AuthenticatedUser:
        self.identities[identity.id] = identity
        self.sessions[token_hash] = (identity.id, expires_at)
        return AuthenticatedUser(**identity.model_dump())

    async def get_session_user(
        self,
        *,
        token_hash: str,
        now: datetime,
    ) -> AuthenticatedUser | None:
        session = self.sessions.get(token_hash)
        if session is None or session[1] <= now:
            return None
        identity = self.identities[session[0]]
        return AuthenticatedUser(
            id=identity.id,
            first_name=identity.first_name,
            last_name=identity.last_name,
            username=identity.username,
            language_code=identity.language_code,
            is_premium=identity.is_premium,
            photo_url=identity.photo_url,
        )

    async def get_user(self, *, user_id: int) -> AuthenticatedUser | None:
        identity = self.identities.get(user_id)
        if identity is None:
            return None
        return AuthenticatedUser(
            id=identity.id,
            first_name=identity.first_name,
            last_name=identity.last_name,
            username=identity.username,
            language_code=identity.language_code,
            is_premium=identity.is_premium,
            photo_url=identity.photo_url,
        )

    async def revoke_session(self, *, token_hash: str, now: datetime) -> None:
        self.sessions.pop(token_hash, None)


class TelegramInitDataTests(unittest.TestCase):
    def setUp(self) -> None:
        self.now = datetime(2026, 8, 7, 12, 0, tzinfo=UTC)
        self.user = {
            "id": 42,
            "first_name": "Даниил",
            "username": "dan",
            "language_code": "ru",
            "photo_url": "https://t.me/i/userpic/320/daniil.svg",
        }

    def test_valid_init_data_is_parsed(self) -> None:
        identity = TelegramInitDataValidator(BOT_TOKEN).validate(
            make_init_data(self.user, self.now),
            now=self.now,
        )

        self.assertEqual(identity.id, 42)
        self.assertEqual(identity.first_name, "Даниил")
        self.assertEqual(identity.photo_url, self.user["photo_url"])

    def test_insecure_photo_url_is_rejected_even_when_signed(self) -> None:
        user = {**self.user, "photo_url": "http://example.com/avatar.jpeg"}

        with self.assertRaises(TelegramInitDataError):
            TelegramInitDataValidator(BOT_TOKEN).validate(
                make_init_data(user, self.now),
                now=self.now,
            )

    def test_tampered_init_data_is_rejected(self) -> None:
        init_data = make_init_data(self.user, self.now).replace("%D0%94", "X", 1)

        with self.assertRaises(TelegramInitDataError):
            TelegramInitDataValidator(BOT_TOKEN).validate(init_data, now=self.now)

    def test_expired_init_data_is_rejected(self) -> None:
        old = datetime(2026, 8, 7, 11, 0, tzinfo=UTC)

        with self.assertRaises(TelegramInitDataError):
            TelegramInitDataValidator(BOT_TOKEN, max_age_seconds=600).validate(
                make_init_data(self.user, old),
                now=self.now,
            )

    def test_duplicate_fields_are_rejected(self) -> None:
        init_data = make_init_data(self.user, self.now) + "&auth_date=1"

        with self.assertRaises(TelegramInitDataError):
            TelegramInitDataValidator(BOT_TOKEN).validate(init_data, now=self.now)


class WebAuthServiceTests(unittest.IsolatedAsyncioTestCase):
    async def test_authenticate_creates_resolvable_opaque_session(self) -> None:
        now = datetime(2026, 8, 7, 12, 0, tzinfo=UTC)
        repository = FakeAuthRepository()
        service = WebAuthService(
            repository,
            TelegramInitDataValidator(BOT_TOKEN),
            session_ttl_seconds=3600,
        )

        session = await service.authenticate(
            make_init_data({"id": 42, "first_name": "Даниил"}, now),
            now=now,
        )

        self.assertNotIn(session.token, repository.sessions)
        self.assertEqual((await service.resolve(session.token, now=now)).id, 42)  # type: ignore[union-attr]
        await service.revoke(session.token, now=now)
        self.assertIsNone(await service.resolve(session.token, now=now))

    async def test_resolve_user_loads_actor_without_creating_browser_session(self) -> None:
        repository = FakeAuthRepository()
        repository.identities[42] = TelegramIdentity(id=42, first_name="Даниил")
        service = WebAuthService(
            repository,
            TelegramInitDataValidator(BOT_TOKEN),
            session_ttl_seconds=3600,
        )

        user = await service.resolve_user(42)

        self.assertEqual(user.id, 42)  # type: ignore[union-attr]
        self.assertEqual(repository.sessions, {})


if __name__ == "__main__":
    unittest.main()
