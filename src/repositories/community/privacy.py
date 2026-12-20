from __future__ import annotations

import asyncpg

from community.privacy import PrivacyRequestView


class PostgresPrivacyRepository:
    def __init__(self, pool: asyncpg.Pool) -> None:
        self.pool = pool

    async def create(
        self,
        *,
        user_id: int,
        request_type: str,
        subject_id: int | None = None,
        request_message: str = "",
    ) -> PrivacyRequestView:
        try:
            row = await self.pool.fetchrow(
                """
                INSERT INTO privacy_requests (
                    user_id, request_type, subject_id, request_message
                )
                VALUES ($1, $2, $3, $4)
                RETURNING *, NULL::text AS user_name
                """,
                user_id,
                request_type,
                subject_id,
                request_message.strip(),
            )
        except asyncpg.UniqueViolationError as error:
            raise ValueError("an active request of this type already exists") from error
        assert row is not None
        return PrivacyRequestView(**dict(row))

    async def list_user(self, *, user_id: int) -> list[PrivacyRequestView]:
        rows = await self.pool.fetch(
            """
            SELECT request.*, NULL::text AS user_name
            FROM privacy_requests AS request
            WHERE request.user_id = $1
            ORDER BY request.created_at DESC
            """,
            user_id,
        )
        return [PrivacyRequestView(**dict(row)) for row in rows]

    async def list_admin(self) -> list[PrivacyRequestView]:
        rows = await self.pool.fetch(
            """
            SELECT request.*,
                   COALESCE(NULLIF(profile.fio, ''), telegram_user.first_name)
                       AS user_name
            FROM privacy_requests AS request
            JOIN telegram_users AS telegram_user
              ON telegram_user.id = request.user_id
            LEFT JOIN profiles AS profile ON profile.user_id = telegram_user.id
            ORDER BY
                CASE request.status WHEN 'submitted' THEN 0 WHEN 'in_progress' THEN 1 ELSE 2 END,
                request.created_at
            """
        )
        return [PrivacyRequestView(**dict(row)) for row in rows]

    async def review(
        self,
        *,
        request_id: int,
        status: str,
        resolution_note: str,
        actor_id: int,
    ) -> PrivacyRequestView | None:
        row = await self.pool.fetchrow(
            """
            UPDATE privacy_requests AS request
            SET status = $2,
                resolution_note = $3,
                handled_by = $4,
                completed_at = CASE
                    WHEN $2 IN ('completed', 'rejected') THEN CURRENT_TIMESTAMP
                    ELSE NULL
                END,
                updated_at = CURRENT_TIMESTAMP
            FROM telegram_users AS telegram_user
            LEFT JOIN profiles AS profile ON profile.user_id = telegram_user.id
            WHERE request.id = $1 AND telegram_user.id = request.user_id
            RETURNING request.*,
                      COALESCE(
                          NULLIF(profile.fio, ''), telegram_user.first_name
                      ) AS user_name
            """,
            request_id,
            status,
            resolution_note,
            actor_id,
        )
        return PrivacyRequestView(**dict(row)) if row else None
