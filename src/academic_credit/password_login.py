"""Password access for existing staff. Never creates users or assigns roles."""
from __future__ import annotations

import asyncio
import hashlib
import hmac
import re
import secrets
from datetime import timedelta

from academic_credit.models import CreditError, now
from community.auth import hash_session_token
from repositories.community.auth import PostgresAuthRepository

# scrypt's 32 MiB / three-pass profile. Bound work independently of HTTP workers.
_hash_slots = asyncio.Semaphore(2)
_PREFIX = "scrypt$32768$8$3$"
_DUMMY = _PREFIX + "00" * 16 + "$" + "00" * 32
_INVALID = "Неверный логин или пароль. Проверьте данные и попробуйте ещё раз."
_SETUP_INVALID = "Ссылка использована или срок её действия истёк. Попросите администратора выдать новую."


def normalize_login(value: str) -> str:
    value = value.strip().removeprefix("@").lower()
    if not re.fullmatch(r"[a-z0-9_][a-z0-9_.-]{2,63}", value):
        raise CreditError("Логин: от 3 до 64 латинских букв, цифр, точек, дефисов или подчёркиваний.")
    return value


def _derive(password: str, salt: bytes) -> bytes:
    return hashlib.scrypt(password.encode("utf-8"), salt=salt, n=32768, r=8, p=3,
                          maxmem=64 * 1024 * 1024, dklen=32)


def _hash(password: str) -> str:
    salt = secrets.token_bytes(16)
    return _PREFIX + salt.hex() + "$" + _derive(password, salt).hex()


def _verify(password: str, encoded: str) -> bool:
    # Accept only our fixed profile; stored data cannot select unbounded work.
    try:
        if not encoded.startswith(_PREFIX):
            return False
        salt, expected = [bytes.fromhex(v) for v in encoded[len(_PREFIX):].split("$")]
        if len(salt) != 16 or len(expected) != 32:
            return False
        return hmac.compare_digest(_derive(password, salt), expected)
    except (ValueError, TypeError):
        return False


async def _work(function, *args):
    # Keep the slot occupied even when a client disconnects during hashing.
    async with _hash_slots:
        task = asyncio.create_task(asyncio.to_thread(function, *args))
        try:
            return await asyncio.shield(task)
        except asyncio.CancelledError:
            await task
            raise


async def _staff(service, db, user_id):
    user = await PostgresAuthRepository._load_user(db, user_id=user_id)
    if not user:
        raise CreditError("Доступ к кабинету не назначен. Обратитесь к администратору.", 403)
    await service.require_staff(user, db)
    return user


async def create_password_setup(service, actor, user_id: int, login: str):
    login = normalize_login(login)
    token = secrets.token_urlsafe(32)
    expires = now() + timedelta(hours=24)
    async with service.pool.acquire() as db, db.transaction():
        await service.require_staff(actor, db, admin=True)
        if not service.owner(actor):
            raise CreditError("Ссылку для создания пароля выдаёт владелец кабинета.", 403)
        await _staff(service, db, user_id)
        await db.execute(
            """INSERT INTO ac_password_accounts(user_id,login,setup_hash,setup_expires_at,created_by)
            VALUES($1,$2,$3,$4,$5) ON CONFLICT(user_id) DO UPDATE SET
            login=$2,setup_hash=$3,setup_expires_at=$4,updated_at=now()""",
            user_id, login, hash_session_token(token), expires, actor.id,
        )
        await service.audit(db, actor.id, "portal.password_setup_created",
                            data={"user_id": user_id, "login": login})
    # No secret is included in audit data, query parameters, or Telegram messages.
    return {"login": login, "setup_token": token, "expires_at": expires}


async def password_setup_info(service, token: str):
    async with service.pool.acquire() as db:
        account = await db.fetchrow(
            "SELECT * FROM ac_password_accounts WHERE setup_hash=$1 AND setup_expires_at>now()",
            hash_session_token(token),
        )
        if not account:
            raise CreditError(_SETUP_INVALID, 410)
        user = await _staff(service, db, account["user_id"])
        return {"login": account["login"], "name": user.profile.fio or user.first_name,
                "expires_at": account["setup_expires_at"]}


async def _session(service, db, user_id):
    token = "acp_" + secrets.token_urlsafe(32)
    token_hash = hash_session_token(token)
    await db.execute(
        "INSERT INTO web_sessions(token_hash,user_id,expires_at) VALUES($1,$2,$3)",
        token_hash, user_id, now() + timedelta(hours=12),
    )
    await db.execute("INSERT INTO ac_password_sessions(token_hash,user_id) VALUES($1,$2)",
                     token_hash, user_id)
    await service.audit(db, user_id, "portal.password_login")
    return {"state": "ready", "token": token}


async def complete_password_setup(service, token: str, password: str):
    if not 12 <= len(password) <= 128 or not password.strip():
        raise CreditError("Пароль должен содержать от 12 до 128 символов и не состоять только из пробелов.")
    # Reject expired/unknown links before doing expensive work.
    await password_setup_info(service, token)
    encoded = await _work(_hash, password)
    async with service.pool.acquire() as db, db.transaction():
        account = await db.fetchrow(
            "SELECT * FROM ac_password_accounts WHERE setup_hash=$1 FOR UPDATE",
            hash_session_token(token),
        )
        if not account or not account["setup_expires_at"] or account["setup_expires_at"] <= now():
            raise CreditError(_SETUP_INVALID, 410)
        user = await _staff(service, db, account["user_id"])
        await db.execute(
            """UPDATE ac_password_accounts SET password_hash=$2,setup_hash=NULL,
            setup_expires_at=NULL,updated_at=now() WHERE user_id=$1""", user.id, encoded,
        )
        # Reset only this person's password sessions, never their Telegram sessions
        # or anybody else's access/roles. Existing owners' access is untouched.
        await db.execute(
            """UPDATE web_sessions SET revoked_at=now() WHERE revoked_at IS NULL
            AND token_hash IN (SELECT token_hash FROM ac_password_sessions WHERE user_id=$1)""", user.id,
        )
        await service.audit(db, user.id, "portal.password_set")
        return await _session(service, db, user.id)


async def password_login(service, login: str, password: str):
    # Unknown accounts run the same KDF, and return the same response.
    try:
        login = normalize_login(login)
    except CreditError:
        login = ""
    account = await service.pool.fetchrow("SELECT * FROM ac_password_accounts WHERE login=$1", login)
    encoded = account["password_hash"] if account and account["password_hash"] else _DUMMY
    bounded_password = password if 0 < len(password) <= 128 else ""
    valid = await _work(_verify, bounded_password, encoded)
    if not account or not account["password_hash"] or not valid or not bounded_password:
        raise CreditError(_INVALID, 401)
    async with service.pool.acquire() as db, db.transaction():
        current = await db.fetchrow("SELECT * FROM ac_password_accounts WHERE user_id=$1 FOR UPDATE", account["user_id"])
        if not current or current["password_hash"] != encoded:
            raise CreditError(_INVALID, 401)
        user = await _staff(service, db, current["user_id"])
        return await _session(service, db, user.id)
