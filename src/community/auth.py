from __future__ import annotations

import hashlib
import hmac
import json
import secrets
from datetime import UTC, datetime, timedelta
from typing import Protocol
from urllib.parse import parse_qsl

from pydantic import ValidationError

from .models import AuthenticatedUser, TelegramIdentity, WebSession


class TelegramInitDataError(ValueError):
    """Raised when Telegram Mini App initData is invalid or stale."""

    def __init__(self, message: str, *, code: str = "invalid") -> None:
        super().__init__(message)
        self.code = code


class TelegramInitDataValidator:
    def __init__(self, bot_token: str, max_age_seconds: int = 600) -> None:
        if not bot_token:
            raise ValueError("bot_token must not be empty")
        if max_age_seconds < 1:
            raise ValueError("max_age_seconds must be positive")
        self.bot_token = bot_token
        self.max_age_seconds = max_age_seconds

    def validate(
        self,
        init_data: str,
        *,
        now: datetime | None = None,
    ) -> TelegramIdentity:
        if not init_data or len(init_data) > 16_384:
            raise TelegramInitDataError(
                "initData is empty or too large",
                code="empty_or_too_large",
            )

        try:
            pairs = parse_qsl(
                init_data,
                keep_blank_values=True,
                strict_parsing=True,
                max_num_fields=100,
            )
        except ValueError as error:
            raise TelegramInitDataError(
                "initData is malformed",
                code="malformed",
            ) from error

        keys = [key for key, _ in pairs]
        if len(keys) != len(set(keys)):
            raise TelegramInitDataError(
                "initData contains duplicate fields",
                code="duplicate_fields",
            )

        values = dict(pairs)
        received_hash = values.pop("hash", None)
        if received_hash is None or len(received_hash) != 64:
            raise TelegramInitDataError(
                "initData hash is missing or malformed",
                code="hash_missing_or_malformed",
            )

        data_check_string = "\n".join(
            f"{key}={value}" for key, value in sorted(values.items())
        )
        secret_key = hmac.new(
            b"WebAppData",
            self.bot_token.encode("utf-8"),
            hashlib.sha256,
        ).digest()
        calculated_hash = hmac.new(
            secret_key,
            data_check_string.encode("utf-8"),
            hashlib.sha256,
        ).hexdigest()
        if not hmac.compare_digest(calculated_hash, received_hash.lower()):
            raise TelegramInitDataError(
                "initData signature is invalid",
                code="signature_invalid",
            )

        current_time = now or datetime.now(UTC)
        if current_time.tzinfo is None:
            current_time = current_time.replace(tzinfo=UTC)
        try:
            auth_date = datetime.fromtimestamp(int(values["auth_date"]), tz=UTC)
        except (KeyError, TypeError, ValueError, OSError) as error:
            raise TelegramInitDataError(
                "auth_date is missing or invalid",
                code="auth_date_invalid",
            ) from error

        age_seconds = (current_time - auth_date).total_seconds()
        if age_seconds < -30:
            raise TelegramInitDataError(
                "auth_date is in the future",
                code="auth_date_future",
            )
        if age_seconds > self.max_age_seconds:
            raise TelegramInitDataError(
                "initData has expired",
                code="expired",
            )

        try:
            user_payload = json.loads(values["user"])
            return TelegramIdentity.model_validate(user_payload)
        except (KeyError, json.JSONDecodeError, ValidationError) as error:
            raise TelegramInitDataError(
                "Telegram user payload is invalid",
                code="user_payload_invalid",
            ) from error


def hash_session_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


class AuthRepository(Protocol):
    async def create_authenticated_session(
        self, *, identity: TelegramIdentity, token_hash: str,
        expires_at: datetime, now: datetime, ensure_owner: bool = False,
    ) -> AuthenticatedUser:
        ...

    async def upsert_identity(self, identity: TelegramIdentity) -> None:
        ...

    async def create_session(
        self,
        *,
        token_hash: str,
        user_id: int,
        expires_at: datetime,
    ) -> None:
        ...

    async def get_session_user(
        self,
        *,
        token_hash: str,
        now: datetime,
    ) -> AuthenticatedUser | None:
        ...

    async def get_user(self, *, user_id: int) -> AuthenticatedUser | None:
        ...

    async def revoke_session(self, *, token_hash: str, now: datetime) -> None:
        ...

    async def ensure_platform_owner(self, *, user_id: int) -> None:
        ...


class WebAuthService:
    def __init__(
        self,
        repository: AuthRepository,
        validator: TelegramInitDataValidator,
        session_ttl_seconds: int = 3600,
        owner_ids: set[int] | None = None,
    ) -> None:
        if session_ttl_seconds < 1:
            raise ValueError("session_ttl_seconds must be positive")
        self.repository = repository
        self.validator = validator
        self.session_ttl_seconds = session_ttl_seconds
        self.owner_ids = owner_ids or set()

    async def authenticate(
        self,
        init_data: str,
        *,
        now: datetime | None = None,
    ) -> WebSession:
        current_time = now or datetime.now(UTC)
        if current_time.tzinfo is None:
            current_time = current_time.replace(tzinfo=UTC)
        identity = self.validator.validate(init_data, now=current_time)
        token = secrets.token_urlsafe(32)
        expires_at = current_time + timedelta(seconds=self.session_ttl_seconds)
        token_hash = hash_session_token(token)
        user = await self.repository.create_authenticated_session(
            identity=identity,
            token_hash=token_hash,
            expires_at=expires_at,
            now=current_time,
            ensure_owner=identity.id in self.owner_ids,
        )
        if user is None:
            raise RuntimeError("created web session could not be loaded")
        return WebSession(token=token, expires_at=expires_at, user=user)

    async def resolve(
        self, token: str, *, now: datetime | None = None
    ) -> AuthenticatedUser | None:
        if not token or len(token) > 256:
            return None
        current_time = now or datetime.now(UTC)
        if current_time.tzinfo is None:
            current_time = current_time.replace(tzinfo=UTC)
        return await self.repository.get_session_user(
            token_hash=hash_session_token(token),
            now=current_time,
        )

    async def resolve_user(self, user_id: int) -> AuthenticatedUser | None:
        if user_id <= 0:
            return None
        return await self.repository.get_user(user_id=user_id)

    async def revoke(self, token: str, *, now: datetime | None = None) -> None:
        current_time = now or datetime.now(UTC)
        if current_time.tzinfo is None:
            current_time = current_time.replace(tzinfo=UTC)
        await self.repository.revoke_session(
            token_hash=hash_session_token(token),
            now=current_time,
        )
