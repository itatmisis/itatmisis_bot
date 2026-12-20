from __future__ import annotations

from datetime import datetime
import json

import asyncpg

from community.consents import (
    PERSONAL_DATA_CONSENT_VERSION,
    PersonalDataConsentStatus,
)
from community.models import (
    AuthenticatedUser,
    PublicProfile,
    RoleAssignment,
    TelegramIdentity,
)


class PostgresAuthRepository:
    def __init__(self, pool: asyncpg.Pool) -> None:
        self.pool = pool

    async def create_authenticated_session(
        self, *, identity: TelegramIdentity, token_hash: str,
        expires_at: datetime, now: datetime, ensure_owner: bool = False,
    ) -> AuthenticatedUser:
        # One acquisition and transaction for the entire login. Cancellation
        # rolls back identity, subscription, owner grant and session together.
        async with self.pool.acquire() as connection:
            async with connection.transaction():
                await self._upsert_identity(connection, identity)
                if ensure_owner:
                    await self._ensure_platform_owner(connection, identity.id)
                await self._create_session(
                    connection, token_hash=token_hash, user_id=identity.id,
                    expires_at=expires_at,
                )
                user = await self._load_user(connection, user_id=identity.id)
                if user is None:
                    raise RuntimeError("created web session could not be loaded")
                return user

    async def upsert_identity(self, identity: TelegramIdentity) -> None:
        async with self.pool.acquire() as connection:
            async with connection.transaction():
                await self._upsert_identity(connection, identity)

    @staticmethod
    async def _upsert_identity(
        connection: asyncpg.Connection | asyncpg.pool.PoolConnectionProxy,
        identity: TelegramIdentity,
    ) -> None:
        await connection.execute(
            """
            INSERT INTO telegram_users (
                id,
                first_name,
                last_name,
                username,
                is_premium,
                language_code,
                photo_url
            )
            VALUES ($1, $2, $3, $4, $5, $6, $7)
            ON CONFLICT (id) DO UPDATE SET
                first_name = EXCLUDED.first_name,
                last_name = EXCLUDED.last_name,
                username = EXCLUDED.username,
                is_premium = EXCLUDED.is_premium,
                language_code = EXCLUDED.language_code,
                photo_url = EXCLUDED.photo_url
            WHERE (telegram_users.first_name, telegram_users.last_name,
                   telegram_users.username, telegram_users.is_premium,
                   telegram_users.language_code, telegram_users.photo_url)
              IS DISTINCT FROM
                  (EXCLUDED.first_name, EXCLUDED.last_name, EXCLUDED.username,
                   EXCLUDED.is_premium, EXCLUDED.language_code, EXCLUDED.photo_url)
            """,
            identity.id,
            identity.first_name,
            identity.last_name,
            identity.username,
            identity.is_premium,
            identity.language_code,
            identity.photo_url,
        )
        await connection.execute(
            """
            INSERT INTO subscriptions (id)
            VALUES ($1)
            ON CONFLICT (id) DO NOTHING
            """,
            identity.id,
        )

    async def create_session(
        self, *, token_hash: str, user_id: int, expires_at: datetime,
    ) -> None:
        async with self.pool.acquire() as connection:
            async with connection.transaction():
                await self._create_session(
                    connection, token_hash=token_hash, user_id=user_id,
                    expires_at=expires_at,
                )

    @staticmethod
    async def _create_session(
        connection: asyncpg.Connection | asyncpg.pool.PoolConnectionProxy,
        *,
        token_hash: str,
        user_id: int,
        expires_at: datetime,
    ) -> None:
        await connection.execute(
            """
            INSERT INTO web_sessions (token_hash, user_id, expires_at)
            VALUES ($1, $2, $3)
            """,
            token_hash,
            user_id,
            expires_at,
        )
        await connection.execute(
            """
            UPDATE web_sessions SET revoked_at = CURRENT_TIMESTAMP
            WHERE id IN (
                SELECT id FROM web_sessions
                WHERE user_id = $1 AND revoked_at IS NULL
                  AND expires_at > CURRENT_TIMESTAMP
                ORDER BY created_at DESC, id DESC
                OFFSET 5
            )
            """,
            user_id,
        )

    async def cleanup_expired_sessions(self, *, batch_size: int = 1000) -> int:
        # Bounded batches shared by both replicas, outside login requests.
        rows = await self.pool.fetch(
            """
            DELETE FROM web_sessions WHERE id IN (
                SELECT id FROM web_sessions
                WHERE expires_at <= CURRENT_TIMESTAMP
                ORDER BY expires_at, id
                LIMIT $1 FOR UPDATE SKIP LOCKED
            ) RETURNING id
            """, batch_size,
        )
        return len(rows)

    async def get_session_user(
        self,
        *,
        token_hash: str,
        now: datetime,
    ) -> AuthenticatedUser | None:
        async with self.pool.acquire() as connection:
            return await self._load_user(
                connection, user_id=None, token_hash=token_hash, now=now,
            )

    async def get_user(self, *, user_id: int) -> AuthenticatedUser | None:
        async with self.pool.acquire() as connection:
            return await self._load_user(connection, user_id=user_id)

    @staticmethod
    async def _load_user(
        connection: asyncpg.Connection | asyncpg.pool.PoolConnectionProxy,
        *,
        user_id: int | None,
        token_hash: str | None = None,
        now: datetime | None = None,
    ) -> AuthenticatedUser | None:
        user = await connection.fetchrow(
            """
            SELECT
                tg.id,
                tg.first_name,
                tg.last_name,
                tg.username,
                tg.language_code,
                tg.is_premium,
                tg.photo_url,
                tg.is_admin,
                pr.public_name,
                pr.fio,
                pr.educational_group,
                pr.bio,
                pr.communication_topics,
                pr.looking_for,
                pr.can_help_with,
                pr.mentor,
                pr.is_alumni,
                pr.public_profile,
                pr.public_profile_decided_at IS NOT NULL AS public_profile_decided,
                pr.public_achievements,
                consent.consent_version,
                consent.accepted_at AS consent_accepted_at,
                consent.source AS consent_source,
                (
                    SELECT COALESCE(jsonb_agg(jsonb_build_object(
                        'role', assignment.role,
                        'scope_type', assignment.scope_type,
                        'scope_id', assignment.scope_id
                    ) ORDER BY assignment.id), '[]'::jsonb)
                    FROM community_role_assignments AS assignment
                    WHERE assignment.user_id = tg.id
                ) AS roles,
                ARRAY(
                    SELECT ar.name
                    FROM admin_rights_users AS aru
                    JOIN admin_rights AS ar ON ar.id = aru.right_id
                    WHERE aru.user_id = tg.id
                    ORDER BY ar.name
                ) AS legacy_rights
            FROM telegram_users AS tg
            LEFT JOIN profiles AS pr ON pr.user_id = tg.id
            LEFT JOIN LATERAL (
                SELECT consent_version, accepted_at, source
                FROM personal_data_consents
                WHERE user_id = tg.id
                  AND consent_version = $2
                  AND revoked_at IS NULL
                ORDER BY accepted_at DESC, id DESC
                LIMIT 1
            ) AS consent ON TRUE
            WHERE tg.id = COALESCE($1::bigint, (
                SELECT user_id FROM web_sessions
                WHERE token_hash = $3
                  AND revoked_at IS NULL
                  AND expires_at > $4
            ))
            """,
            user_id,
            PERSONAL_DATA_CONSENT_VERSION,
            token_hash,
            now,
        )
        if user is None:
            return None
        role_rows = user["roles"]
        if isinstance(role_rows, str):
            role_rows = json.loads(role_rows)

        return AuthenticatedUser(
            id=user["id"],
            first_name=user["first_name"],
            last_name=user["last_name"],
            username=user["username"],
            language_code=user["language_code"] or "ru",
            is_premium=bool(user["is_premium"]),
            photo_url=user["photo_url"],
            is_admin=bool(user["is_admin"]),
            roles=[
                RoleAssignment(
                    role=row["role"],
                    scope_type=row["scope_type"],
                    scope_id=row["scope_id"],
                )
                for row in role_rows
            ],
            legacy_rights=list(user["legacy_rights"]),
            personal_data_consent=PersonalDataConsentStatus(
                accepted=user["consent_version"] is not None,
                accepted_version=user["consent_version"],
                accepted_at=user["consent_accepted_at"],
                source=user["consent_source"],
            ),
            profile=PublicProfile(
                public_name=user["public_name"],
                fio=user["fio"],
                educational_group=user["educational_group"],
                bio=user["bio"],
                communication_topics=list(user["communication_topics"] or []),
                looking_for=list(user["looking_for"] or []),
                can_help_with=list(user["can_help_with"] or []),
                mentor=bool(user["mentor"]),
                is_alumni=bool(user["is_alumni"]),
                public_profile=bool(user["public_profile"]),
                public_profile_decided=bool(user["public_profile_decided"]),
                public_achievements=(
                    True
                    if user["public_achievements"] is None
                    else bool(user["public_achievements"])
                ),
            ),
        )

    async def revoke_session(self, *, token_hash: str, now: datetime) -> None:
        await self.pool.execute(
            """
            UPDATE web_sessions
            SET revoked_at = COALESCE(revoked_at, $2)
            WHERE token_hash = $1
            """,
            token_hash,
            now,
        )

    async def ensure_platform_owner(self, *, user_id: int) -> None:
        async with self.pool.acquire() as connection:
            await self._ensure_platform_owner(connection, user_id)

    @staticmethod
    async def _ensure_platform_owner(
        connection: asyncpg.Connection | asyncpg.pool.PoolConnectionProxy,
        user_id: int,
    ) -> None:
        await connection.execute(
            """
            INSERT INTO community_role_assignments (
                user_id, role, scope_type, scope_id, granted_by
            )
            VALUES ($1, 'owner', 'platform', NULL, $1)
            ON CONFLICT DO NOTHING
            """,
            user_id,
        )
