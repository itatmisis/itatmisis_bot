from __future__ import annotations

from datetime import datetime
import hashlib
import re

import asyncpg

from community.cms_auth import CmsActor, CmsLoginChallengeResult, CmsPermission
from community.consents import PERSONAL_DATA_CONSENT_VERSION


TOKEN = re.compile(r"^[A-Za-z0-9_-]{32,56}$")
ALL_PERMISSIONS: tuple[CmsPermission, ...] = (
    "administration",
    "content",
    "mentorship",
    "analytics",
)

ADMIN_ROLES = frozenset(
    {
        "owner",
        "platform_admin",
        "community_manager",
        "content_editor",
        "event_organizer",
        "course_editor",
        "course_teacher",
        "course_admin",
        "analyst",
        "external_consultant",
        "coworking_manager",
        "mentorship_manager",
    }
)
ADMIN_LEGACY_RIGHTS = frozenset({"itam_broadcast", "coworking", "digest"})


class PostgresCmsAuthRepository:
    def __init__(self, pool: asyncpg.Pool) -> None:
        self.pool = pool

    @staticmethod
    def token_hash(token: str) -> str:
        if not TOKEN.fullmatch(token):
            raise ValueError("invalid CMS login token")
        return hashlib.sha256(token.encode("ascii")).hexdigest()

    @staticmethod
    async def _actor(
        connection: asyncpg.Connection | asyncpg.pool.PoolConnectionProxy,
        user_id: int,
    ) -> CmsActor | None:
        user = await connection.fetchrow(
            """
            SELECT tg.id,
                   COALESCE(
                       NULLIF(profile.fio, ''),
                       NULLIF(concat_ws(' ', tg.first_name, tg.last_name), ''),
                       tg.username,
                       tg.id::text
                   ) AS display_name,
                   tg.username
            FROM telegram_users AS tg
            LEFT JOIN profiles AS profile ON profile.user_id = tg.id
            WHERE tg.id = $1
              AND EXISTS (
                  SELECT 1
                  FROM personal_data_consents AS consent
                  WHERE consent.user_id = tg.id
                    AND consent.consent_version = $2
                    AND consent.revoked_at IS NULL
              )
            """,
            user_id,
            PERSONAL_DATA_CONSENT_VERSION,
        )
        if user is None:
            return None
        rows = await connection.fetch(
            """
            SELECT role, scope_type, scope_id
            FROM community_role_assignments
            WHERE user_id = $1
            """,
            user_id,
        )
        roles = {str(row["role"]) for row in rows}
        if "external_consultant" in roles:
            return CmsActor(
                id=int(user["id"]),
                display_name=str(user["display_name"]),
                username=user["username"],
                permissions=["administration"],
            )
        broad_roles = {
            str(row["role"])
            for row in rows
            if row["scope_type"] == "platform"
            or (row["scope_type"] == "community" and row["scope_id"] == 1)
        }
        legacy_rows = await connection.fetch(
            """
            SELECT rights.name
            FROM admin_rights_users AS assignments
            JOIN admin_rights AS rights ON rights.id = assignments.right_id
            WHERE assignments.user_id = $1
            """,
            user_id,
        )
        legacy_rights = {str(row["name"]) for row in legacy_rows}
        permissions: set[CmsPermission] = set()
        if roles & ADMIN_ROLES or legacy_rights & ADMIN_LEGACY_RIGHTS:
            permissions.add("administration")
        if broad_roles & {"owner", "platform_admin", "community_manager"}:
            permissions.update(ALL_PERMISSIONS)
        if "content_editor" in broad_roles:
            permissions.add("content")
        if "mentorship_manager" in broad_roles:
            permissions.add("mentorship")
        if "analyst" in broad_roles:
            permissions.add("analytics")
        if not permissions:
            return None
        return CmsActor(
            id=int(user["id"]),
            display_name=str(user["display_name"]),
            username=user["username"],
            permissions=[
                permission
                for permission in ALL_PERMISSIONS
                if permission in permissions
            ],
        )

    async def actor(self, *, user_id: int) -> CmsActor | None:
        async with self.pool.acquire() as connection:
            return await self._actor(connection, user_id)

    async def create_challenge(
        self,
        *,
        token: str,
        ttl_seconds: int = 300,
    ) -> datetime:
        digest = self.token_hash(token)
        async with self.pool.acquire() as connection:
            async with connection.transaction():
                await connection.execute(
                    """
                    DELETE FROM cms_login_challenges
                    WHERE expires_at < CURRENT_TIMESTAMP - INTERVAL '1 day'
                       OR consumed_at < CURRENT_TIMESTAMP - INTERVAL '1 day'
                    """
                )
                return await connection.fetchval(
                    """
                    INSERT INTO cms_login_challenges (token_hash, expires_at)
                    VALUES (
                        $1,
                        CURRENT_TIMESTAMP + ($2 * INTERVAL '1 second')
                    )
                    RETURNING expires_at
                    """,
                    digest,
                    ttl_seconds,
                )

    async def approve_challenge(self, *, token: str, user_id: int) -> bool:
        digest = self.token_hash(token)
        async with self.pool.acquire() as connection:
            async with connection.transaction():
                if await self._actor(connection, user_id) is None:
                    return False
                updated = await connection.fetchval(
                    """
                    UPDATE cms_login_challenges
                    SET approved_by = $2,
                        approved_at = CURRENT_TIMESTAMP
                    WHERE token_hash = $1
                      AND approved_by IS NULL
                      AND consumed_at IS NULL
                      AND expires_at > CURRENT_TIMESTAMP
                    RETURNING TRUE
                    """,
                    digest,
                    user_id,
                )
                return bool(updated)

    async def consume_challenge(self, *, token: str) -> CmsLoginChallengeResult:
        digest = self.token_hash(token)
        async with self.pool.acquire() as connection:
            async with connection.transaction():
                row = await connection.fetchrow(
                    """
                    SELECT approved_by, expires_at, consumed_at
                    FROM cms_login_challenges
                    WHERE token_hash = $1
                    FOR UPDATE
                    """,
                    digest,
                )
                if row is None or row["consumed_at"] is not None:
                    return CmsLoginChallengeResult(status="expired")
                if row["expires_at"] <= datetime.now(row["expires_at"].tzinfo):
                    return CmsLoginChallengeResult(
                        status="expired",
                        expires_at=row["expires_at"],
                    )
                if row["approved_by"] is None:
                    return CmsLoginChallengeResult(
                        status="pending",
                        expires_at=row["expires_at"],
                    )
                actor = await self._actor(connection, int(row["approved_by"]))
                if actor is None:
                    return CmsLoginChallengeResult(
                        status="denied",
                        expires_at=row["expires_at"],
                    )
                await connection.execute(
                    """
                    UPDATE cms_login_challenges
                    SET consumed_at = CURRENT_TIMESTAMP
                    WHERE token_hash = $1
                    """,
                    digest,
                )
                return CmsLoginChallengeResult(
                    status="approved",
                    expires_at=row["expires_at"],
                    actor=actor,
                )
