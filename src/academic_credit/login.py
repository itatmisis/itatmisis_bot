from __future__ import annotations

import secrets
from datetime import timedelta
from typing import Any, cast

from academic_credit.models import CreditError, now
from community.auth import hash_session_token
from repositories.community.auth import PostgresAuthRepository


class _ConnectionAcquire:
    def __init__(self, db: Any) -> None:
        self._db = db

    async def __aenter__(self) -> Any:
        return self._db

    async def __aexit__(self, exc_type: Any, exc: Any, tb: Any) -> bool:
        return False


class _SingleConnectionPool:
    """Reuse an already-acquired DB connection without nested pool.acquire()."""

    def __init__(self, db: Any) -> None:
        self._db = db

    def acquire(self) -> _ConnectionAcquire:
        return _ConnectionAcquire(self._db)


async def create_login(service, bot_username):
    if not bot_username:
        raise CreditError("Для входа настройте имя Telegram-бота", 503)
    token, poll = secrets.token_urlsafe(24), secrets.token_urlsafe(32)
    await service.pool.execute(
        """INSERT INTO ac_logins(token_hash,poll_hash,expires_at)
        VALUES($1,$2,$3)""",
        hash_session_token(token),
        hash_session_token(poll),
        now() + timedelta(minutes=5),
    )
    return {
        "poll_token": poll,
        "url": f"https://t.me/{bot_username}?start=credit_{token}",
        "expires_in": 300,
    }


async def confirm_login(service, user_id, token):
    user = await PostgresAuthRepository(service.pool).get_user(user_id=user_id)
    if not user:
        raise CreditError("Сначала откройте главное меню бота", 403)
    await service.require_staff(user)
    result = await service.pool.execute(
        """UPDATE ac_logins SET user_id=$2 WHERE token_hash=$1
        AND expires_at>now() AND consumed_at IS NULL AND user_id IS NULL""",
        hash_session_token(token),
        user_id,
    )
    if result != "UPDATE 1":
        raise CreditError("Ссылка использована или истекла. Начните вход заново.")


async def poll_login(service, poll):
    async with service.pool.acquire() as db, db.transaction():
        login = await db.fetchrow(
            "SELECT * FROM ac_logins WHERE poll_hash=$1 FOR UPDATE",
            hash_session_token(poll),
        )
        if not login or login["expires_at"] <= now() or login["consumed_at"]:
            raise CreditError("Вход истёк. Начните заново.", 410)
        if not login["user_id"]:
            return {"state": "pending"}
        user = await PostgresAuthRepository(
            cast(Any, _SingleConnectionPool(db))
        ).get_user(user_id=login["user_id"])
        if not user:
            raise CreditError("Пользователь не найден", 403)
        await service.require_staff(user, db)
        token = secrets.token_urlsafe(32)
        # Creating academic access does not assign community roles or revoke other sessions.
        await db.execute(
            "INSERT INTO web_sessions(token_hash,user_id,expires_at) VALUES($1,$2,$3)",
            hash_session_token(token),
            user.id,
            now() + timedelta(hours=12),
        )
        await db.execute(
            "UPDATE ac_logins SET consumed_at=now() WHERE token_hash=$1",
            login["token_hash"],
        )
        await service.audit(db, user.id, "portal.login")
        return {"state": "ready", "token": token}
