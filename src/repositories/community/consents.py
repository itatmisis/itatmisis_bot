from __future__ import annotations

import json

import asyncpg

from community.consents import (
    PERSONAL_DATA_CONSENT_DOCUMENT_SHA256,
    PERSONAL_DATA_CONSENT_TEXT,
    PERSONAL_DATA_CONSENT_URL,
    PERSONAL_DATA_CONSENT_VERSION,
    PersonalDataConsentSource,
    PersonalDataConsentStatus,
)


class PostgresPersonalDataConsentRepository:
    def __init__(self, pool: asyncpg.Pool) -> None:
        self.pool = pool

    async def status(self, *, user_id: int) -> PersonalDataConsentStatus:
        row = await self.pool.fetchrow(
            """
            SELECT consent_version, accepted_at, source
            FROM personal_data_consents
            WHERE user_id = $1
              AND consent_version = $2
              AND revoked_at IS NULL
            ORDER BY accepted_at DESC, id DESC
            LIMIT 1
            """,
            user_id,
            PERSONAL_DATA_CONSENT_VERSION,
        )
        if row is None:
            return PersonalDataConsentStatus()
        return PersonalDataConsentStatus(
            accepted=True,
            accepted_version=row["consent_version"],
            accepted_at=row["accepted_at"],
            source=row["source"],
        )

    async def has_current(self, *, user_id: int) -> bool:
        return bool(
            await self.pool.fetchval(
                """
                SELECT EXISTS (
                    SELECT 1
                    FROM personal_data_consents
                    WHERE user_id = $1
                      AND consent_version = $2
                      AND revoked_at IS NULL
                )
                """,
                user_id,
                PERSONAL_DATA_CONSENT_VERSION,
            )
        )

    async def accept(
        self,
        *,
        user_id: int,
        source: PersonalDataConsentSource,
        telegram_update_id: int | None = None,
    ) -> PersonalDataConsentStatus:
        await self.pool.execute(
            """
            INSERT INTO personal_data_consents (
                user_id,
                consent_version,
                consent_text,
                document_url,
                document_sha256,
                source,
                telegram_update_id
            )
            VALUES ($1, $2, $3, $4, $5, $6, $7)
            ON CONFLICT (user_id, consent_version) WHERE revoked_at IS NULL
            DO NOTHING
            """,
            user_id,
            PERSONAL_DATA_CONSENT_VERSION,
            PERSONAL_DATA_CONSENT_TEXT,
            PERSONAL_DATA_CONSENT_URL,
            PERSONAL_DATA_CONSENT_DOCUMENT_SHA256,
            source,
            telegram_update_id,
        )
        return await self.status(user_id=user_id)

    async def revoke(
        self,
        *,
        user_id: int,
        keep_token_hash: str | None = None,
    ) -> PersonalDataConsentStatus:
        async with self.pool.acquire() as connection:
            async with connection.transaction():
                await connection.execute(
                    """
                    UPDATE personal_data_consents
                    SET revoked_at = CURRENT_TIMESTAMP
                    WHERE user_id = $1
                      AND revoked_at IS NULL
                    """,
                    user_id,
                )
                await connection.execute(
                    """
                    UPDATE profiles
                    SET public_profile = FALSE
                    WHERE user_id = $1
                      AND public_profile = TRUE
                    """,
                    user_id,
                )
                if keep_token_hash is not None:
                    await connection.execute(
                        """
                        UPDATE web_sessions
                        SET revoked_at = CURRENT_TIMESTAMP
                        WHERE user_id = $1
                          AND revoked_at IS NULL
                          AND token_hash <> $2
                        """,
                        user_id,
                        keep_token_hash,
                    )
                await connection.execute(
                    """
                    INSERT INTO admin_audit_log (
                        actor_id,
                        action,
                        entity_type,
                        entity_id,
                        details
                    )
                    VALUES ($1, $2, $3, $4, $5::jsonb)
                    """,
                    user_id,
                    "personal_data_consent.revoked",
                    "personal_data_consent",
                    str(user_id),
                    json.dumps({"consent_version": PERSONAL_DATA_CONSENT_VERSION}),
                )
        return await self.status(user_id=user_id)
