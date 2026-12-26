from __future__ import annotations

from datetime import datetime

import asyncpg

from .base import UserRepositoryBase
from .models import AdminRights, TelegramUser, UserProfile
from repositories.subscriptions import SUBSCRIPTION_COLUMNS
from community.consents import PERSONAL_DATA_CONSENT_VERSION


class UserRepositoryPostgres(UserRepositoryBase):
    def __init__(self, pool: asyncpg.Pool) -> None:
        self.pool = pool

    async def get_user(
        self, tg_id: int, include_profile: bool = False
    ) -> TelegramUser | None:
        async with self.pool.acquire() as connection:
            if include_profile:
                row = await connection.fetchrow(
                    """
                    SELECT
                        tg.id,
                        tg.first_name,
                        tg.last_name,
                        tg.username,
                        tg.is_premium,
                        tg.language_code,
                        tg.is_admin,
                        pr.public_name,
                        pr.fio,
                        pr.email,
                        pr.educational_group,
                        pr.portfolio_link,
                        pr.majors,
                        pr.external_links,
                        pr.skills,
                        pr.mentor,
                        pr.company,
                        pr.is_alumni
                    FROM telegram_users AS tg
                    LEFT JOIN profiles AS pr ON tg.id = pr.user_id
                    WHERE tg.id = $1
                    """,
                    tg_id,
                )
            else:
                row = await connection.fetchrow(
                    """
                    SELECT
                        id,
                        first_name,
                        last_name,
                        username,
                        is_premium,
                        language_code,
                        is_admin
                    FROM telegram_users
                    WHERE id = $1
                    """,
                    tg_id,
                )

            if row is None:
                return None

            admin_rights = AdminRights(right_model={})
            if row["is_admin"]:
                admin_rights = await self._get_user_admin_rights(connection, tg_id)

            profile = UserProfile()
            if include_profile:
                profile = UserProfile(
                    public_name=row["public_name"],
                    fio=row["fio"],
                    email=row["email"],
                    educational_group=row["educational_group"],
                    portfolio_link=row["portfolio_link"],
                    majors=row["majors"],
                    external_links=row["external_links"],
                    skills=row["skills"],
                    mentor_status=row["mentor"],
                    company=row["company"],
                    is_alumni=bool(row["is_alumni"]),
                )

            return TelegramUser(
                tg_id=row["id"],
                first_name=row["first_name"],
                last_name=row["last_name"],
                username=row["username"],
                is_premium=row["is_premium"],
                language_code=row["language_code"],
                is_admin=bool(row["is_admin"]),
                profile=profile,
                admin_rights=admin_rights,
            )

    async def _get_user_admin_rights(
        self,
        connection: asyncpg.Connection | asyncpg.pool.PoolConnectionProxy,
        tg_id: int,
    ) -> AdminRights:
        rows = await connection.fetch(
            """
            SELECT ar.name AS admin_right, ar.id AS right_id
            FROM admin_rights_users AS uar
            JOIN admin_rights AS ar ON uar.right_id = ar.id
            WHERE uar.user_id = $1
            """,
            tg_id,
        )
        return AdminRights(
            right_model={row["right_id"]: row["admin_right"] for row in rows}
        )

    async def get_user_admin_rights(self, tg_id: int) -> AdminRights:
        async with self.pool.acquire() as connection:
            return await self._get_user_admin_rights(connection, tg_id)

    async def get_users(self, limit: int = 10, offset: int = 0) -> list[TelegramUser]:
        rows = await self.pool.fetch(
            """
            SELECT
                tg.id,
                tg.first_name,
                tg.last_name,
                tg.username,
                tg.is_premium,
                tg.language_code,
                tg.is_admin,
                pr.public_name,
                pr.fio,
                pr.email,
                pr.educational_group,
                pr.portfolio_link,
                pr.majors,
                pr.external_links,
                pr.skills,
                pr.mentor,
                pr.company,
                pr.is_alumni
            FROM telegram_users AS tg
            LEFT JOIN profiles AS pr ON tg.id = pr.user_id
            ORDER BY tg.id
            LIMIT $1 OFFSET $2
            """,
            limit,
            offset,
        )
        return [self._user_with_profile(row) for row in rows]

    async def get_users_after_timestamp(
        self, timestamp_bound: datetime
    ) -> list[TelegramUser]:
        if timestamp_bound.tzinfo is None:
            timestamp_bound = timestamp_bound.astimezone()
        rows = await self.pool.fetch(
            """
            SELECT
                tg.id,
                tg.first_name,
                tg.last_name,
                tg.username,
                tg.is_premium,
                tg.language_code,
                tg.is_admin,
                tg.timestamp,
                pr.public_name,
                pr.fio,
                pr.email,
                pr.educational_group,
                pr.portfolio_link,
                pr.majors,
                pr.external_links,
                pr.skills,
                pr.mentor,
                pr.company,
                pr.is_alumni
            FROM telegram_users AS tg
            LEFT JOIN profiles AS pr ON tg.id = pr.user_id
            WHERE tg.timestamp > $1
              AND EXISTS (
                  SELECT 1
                  FROM personal_data_consents AS pdc
                  WHERE pdc.user_id = tg.id
                    AND pdc.revoked_at IS NULL
              )
            ORDER BY tg.timestamp
            """,
            timestamp_bound,
        )
        return [self._user_with_profile(row, include_timestamp=True) for row in rows]

    @staticmethod
    def _user_with_profile(
        row: asyncpg.Record, include_timestamp: bool = False
    ) -> TelegramUser:
        return TelegramUser(
            tg_id=row["id"],
            first_name=row["first_name"],
            last_name=row["last_name"],
            username=row["username"],
            is_premium=row["is_premium"],
            language_code=row["language_code"],
            is_admin=bool(row["is_admin"]),
            timestamp=row["timestamp"] if include_timestamp else None,
            profile=UserProfile(
                public_name=row["public_name"],
                fio=row["fio"],
                email=row["email"],
                educational_group=row["educational_group"],
                portfolio_link=row["portfolio_link"],
                majors=row["majors"],
                external_links=row["external_links"],
                skills=row["skills"],
                mentor_status=row["mentor"],
                company=row["company"],
                is_alumni=bool(row["is_alumni"]),
            ),
        )

    async def save_user(
        self,
        tg_id: int,
        first_name: str,
        last_name: str | None,
        username: str | None,
        is_premium: bool = False,
        language_code: str = "ru",
        *,
        private_contact: bool = False,
    ) -> None:
        async with self.pool.acquire() as connection:
            async with connection.transaction():
                await connection.execute(
                    """
                    INSERT INTO telegram_users (
                        id,
                        first_name,
                        last_name,
                        username,
                        is_premium,
                        language_code
                    ) VALUES ($1, $2, $3, $4, $5, $6)
                    ON CONFLICT (id) DO UPDATE SET
                        first_name = EXCLUDED.first_name,
                        last_name = EXCLUDED.last_name,
                        username = EXCLUDED.username,
                        is_premium = EXCLUDED.is_premium,
                        language_code = EXCLUDED.language_code
                    """,
                    tg_id,
                    first_name,
                    last_name,
                    username,
                    is_premium,
                    language_code,
                )
                await connection.execute(
                    """
                    INSERT INTO subscriptions (id) VALUES ($1)
                    ON CONFLICT (id) DO UPDATE
                    SET coworking_unavailable_reason = NULL,
                        coworking_delivery_updated_at = clock_timestamp()
                    WHERE $2 AND (subscriptions.coworking
                        OR subscriptions.coworking_unavailable_reason IS NOT NULL)
                    """,
                    tg_id,
                    private_contact,
                )

    async def is_admin(self, tg_id: int) -> bool:
        value = await self.pool.fetchval(
            "SELECT is_admin FROM telegram_users WHERE id = $1", tg_id
        )
        return bool(value)

    async def get_admins(self) -> list[int]:
        rows = await self.pool.fetch(
            """
            SELECT tg.id
            FROM telegram_users AS tg
            WHERE (
                tg.is_admin = TRUE
                OR EXISTS (
                   SELECT 1
                   FROM community_role_assignments AS assignment
                   WHERE assignment.user_id = tg.id
                )
              )
              AND EXISTS (
                  SELECT 1
                  FROM personal_data_consents AS consent
                  WHERE consent.user_id = tg.id
                    AND consent.consent_version = $1
                    AND consent.revoked_at IS NULL
              )
            ORDER BY tg.id
            """,
            PERSONAL_DATA_CONSENT_VERSION,
        )
        return [row["id"] for row in rows]

    async def create_invite_code(
        self, code: str, admin_id: int, rights_ids: list[int]
    ) -> None:
        async with self.pool.acquire() as connection:
            async with connection.transaction():
                is_admin = await connection.fetchval(
                    """
                    SELECT is_admin
                    FROM telegram_users
                    WHERE id = $1
                    FOR UPDATE
                    """,
                    admin_id,
                )
                if not is_admin:
                    raise PermissionError("Invite creator is not an administrator")

                allowed_rows = await connection.fetch(
                    """
                    SELECT right_id
                    FROM admin_rights_users
                    WHERE user_id = $1
                    """,
                    admin_id,
                )
                allowed_rights = {row["right_id"] for row in allowed_rows}
                requested_rights = set(rights_ids)
                if not requested_rights or not requested_rights <= allowed_rights:
                    raise PermissionError(
                        "Invite creator cannot delegate the requested rights"
                    )

                await connection.execute(
                    """
                    INSERT INTO admin_invite_codes (
                        admin_id,
                        code,
                        rights_ids,
                        expires_at
                    )
                    VALUES (
                        $1,
                        $2,
                        $3,
                        CURRENT_TIMESTAMP + INTERVAL '30 minutes'
                    )
                    """,
                    admin_id,
                    code,
                    rights_ids,
                )

    async def use_invite_code(self, code: str, user_id: int) -> int:
        async with self.pool.acquire() as connection:
            async with connection.transaction():
                invite = await connection.fetchrow(
                    """
                    SELECT
                        admin_id,
                        user_id,
                        rights_ids,
                        activated_at,
                        expires_at <= CURRENT_TIMESTAMP AS expired
                    FROM admin_invite_codes
                    WHERE code = $1
                    FOR UPDATE
                    """,
                    code,
                )
                if invite is None:
                    raise ValueError("Invite code not found")
                if invite["activated_at"] is not None:
                    raise ValueError(f"Code already activated by {invite['user_id']}")
                if invite["expired"]:
                    raise ValueError("Invite code expired")

                await connection.fetchrow(
                    "SELECT id FROM telegram_users WHERE id = $1 FOR UPDATE",
                    user_id,
                )
                is_external_consultant = await connection.fetchval(
                    """
                    SELECT EXISTS (
                        SELECT 1 FROM community_role_assignments
                        WHERE user_id = $1 AND role = 'external_consultant'
                    )
                    """,
                    user_id,
                )
                if is_external_consultant:
                    raise ValueError(
                        "Роль внешнего консультанта нельзя совмещать с правами администратора"
                    )

                await connection.execute(
                    """
                    UPDATE admin_invite_codes
                    SET user_id = $1, activated_at = CURRENT_TIMESTAMP
                    WHERE code = $2
                    """,
                    user_id,
                    code,
                )
                await connection.execute(
                    "UPDATE telegram_users SET is_admin = TRUE WHERE id = $1",
                    user_id,
                )
                await connection.executemany(
                    """
                    INSERT INTO admin_rights_users (user_id, right_id)
                    VALUES ($1, $2)
                    """,
                    [(user_id, right_id) for right_id in invite["rights_ids"]],
                )
                return invite["admin_id"]

    async def save_profile_data(
        self,
        tg_id: int,
        fio: str | None = None,
        email: str | None = None,
        educational_group: str | None = None,
        portfolio_link: str | None = None,
        majors: list[str] | None = None,
        external_links: list[str] | None = None,
        skills: list[str] | None = None,
        mentor_status: bool = False,
        company: str | None = None,
        is_alumni: bool = False,
        public_name: str | None = None,
    ) -> None:
        await self.pool.execute(
            """
            INSERT INTO profiles (
                user_id,
                fio,
                email,
                educational_group,
                portfolio_link,
                majors,
                external_links,
                skills,
                mentor,
                company,
                is_alumni,
                public_name
            ) VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10, $11, $12)
            ON CONFLICT (user_id) DO UPDATE SET
                public_name = COALESCE(EXCLUDED.public_name, profiles.public_name),
                fio = EXCLUDED.fio,
                email = EXCLUDED.email,
                educational_group = EXCLUDED.educational_group,
                portfolio_link = EXCLUDED.portfolio_link,
                majors = EXCLUDED.majors,
                external_links = EXCLUDED.external_links,
                skills = EXCLUDED.skills,
                mentor = EXCLUDED.mentor,
                company = EXCLUDED.company,
                is_alumni = EXCLUDED.is_alumni
            """,
            tg_id,
            fio,
            email,
            educational_group,
            portfolio_link,
            majors,
            external_links,
            skills,
            mentor_status,
            company,
            is_alumni,
            public_name,
        )

    async def get_broadcast_users(
        self, auditory: str, *, include_alumni: bool = False
    ) -> list[int]:
        if auditory == "all":
            rows = await self.pool.fetch(
                """
                SELECT subscription.id
                FROM subscriptions AS subscription
                LEFT JOIN profiles AS profile ON profile.user_id = subscription.id
                WHERE ($1 OR NOT COALESCE(profile.is_alumni, FALSE))
                  AND EXISTS (
                      SELECT 1
                      FROM personal_data_consents AS consent
                      WHERE consent.user_id = subscription.id
                        AND consent.consent_version = $2
                        AND consent.revoked_at IS NULL
                  )
                """,
                include_alumni,
                PERSONAL_DATA_CONSENT_VERSION,
            )
        elif auditory == "coworking":
            rows = await self.pool.fetch(
                """
                SELECT subscription.id
                FROM subscriptions AS subscription
                LEFT JOIN profiles AS profile ON profile.user_id = subscription.id
                WHERE subscription.coworking = TRUE
                  AND subscription.coworking_unavailable_reason IS NULL
                  AND ($1 OR NOT COALESCE(profile.is_alumni, FALSE))
                  AND (
                      EXISTS (
                          SELECT 1
                          FROM personal_data_consents AS consent
                          WHERE consent.user_id = subscription.id
                            AND consent.consent_version = $2
                            AND consent.revoked_at IS NULL
                      )
                      OR NOT EXISTS (
                          SELECT 1
                          FROM personal_data_consents AS consent
                          WHERE consent.user_id = subscription.id
                            AND consent.consent_version = $2
                      )
                  )
                """,
                include_alumni,
                PERSONAL_DATA_CONSENT_VERSION,
            )
        else:
            if auditory not in SUBSCRIPTION_COLUMNS:
                raise ValueError(f"Unknown broadcast audience: {auditory}")
            rows = await self.pool.fetch(
                f"""
                SELECT subscription.id
                FROM subscriptions AS subscription
                LEFT JOIN profiles AS profile ON profile.user_id = subscription.id
                WHERE subscription.{auditory} = TRUE
                  AND ($1 OR NOT COALESCE(profile.is_alumni, FALSE))
                  AND EXISTS (
                      SELECT 1
                      FROM personal_data_consents AS consent
                      WHERE consent.user_id = subscription.id
                        AND consent.consent_version = $2
                        AND consent.revoked_at IS NULL
                  )
                """,  # noqa: S608
                include_alumni,
                PERSONAL_DATA_CONSENT_VERSION,
            )
        return [row["id"] for row in rows]

    async def filter_broadcast_users(self, user_ids: list[int]) -> list[int]:
        candidates = sorted({user_id for user_id in user_ids if user_id > 0})
        if not candidates:
            return []
        rows = await self.pool.fetch(
            """
            SELECT candidate.user_id
            FROM unnest($1::bigint[]) AS candidate(user_id)
            WHERE EXISTS (
                SELECT 1
                FROM personal_data_consents AS consent
                WHERE consent.user_id = candidate.user_id
                  AND consent.consent_version = $2
                  AND consent.revoked_at IS NULL
            )
            ORDER BY candidate.user_id
            """,
            candidates,
            PERSONAL_DATA_CONSENT_VERSION,
        )
        return [int(row["user_id"]) for row in rows]
