from __future__ import annotations

import asyncpg

from community.collaboration import (
    CAN_HELP_WITH_OPTIONS,
    LOOKING_FOR_OPTIONS,
    public_tags,
)
from community.models import PublicProfile
from community.profiles import (
    ProfileUpdate,
    ProfileVisibilitySource,
    PublicAchievement,
    PublicMemberProfile,
)


class PostgresProfileRepository:
    def __init__(self, pool: asyncpg.Pool) -> None:
        self.pool = pool

    async def update(self, *, user_id: int, payload: ProfileUpdate) -> PublicProfile:
        fields = payload.model_dump(exclude_unset=True)
        async with self.pool.acquire() as connection:
            async with connection.transaction():
                await connection.execute(
                    "INSERT INTO profiles (user_id) VALUES ($1) ON CONFLICT DO NOTHING",
                    user_id,
                )
                if fields:
                    values: list[object] = [user_id]
                    assignments: list[str] = []
                    for field, value in fields.items():
                        values.append(value)
                        assignments.append(f"{field} = ${len(values)}")
                    if "public_profile" in fields:
                        assignments.extend(
                            [
                                "public_profile_decided_at = CURRENT_TIMESTAMP",
                                "public_profile_decision_source = 'mini_app_settings'",
                            ]
                        )
                    await connection.execute(
                        f"UPDATE profiles SET {', '.join(assignments)} WHERE user_id = $1",  # noqa: S608
                        *values,
                    )
                row = await connection.fetchrow(
                    """
                    SELECT public_name, fio, educational_group, bio, communication_topics,
                           looking_for, can_help_with,
                           mentor, is_alumni, public_profile,
                           public_profile_decided_at IS NOT NULL AS public_profile_decided,
                           public_achievements
                    FROM profiles WHERE user_id = $1
                    """,
                    user_id,
                )
        assert row is not None
        return PublicProfile(
            public_name=row["public_name"],
            fio=row["fio"],
            educational_group=row["educational_group"],
            bio=row["bio"],
            communication_topics=list(row["communication_topics"] or []),
            looking_for=list(row["looking_for"] or []),
            can_help_with=list(row["can_help_with"] or []),
            mentor=bool(row["mentor"]),
            is_alumni=bool(row["is_alumni"]),
            public_profile=bool(row["public_profile"]),
            public_profile_decided=bool(row["public_profile_decided"]),
            public_achievements=bool(row["public_achievements"]),
        )

    async def visibility_decided(self, user_id: int) -> bool:
        value = await self.pool.fetchval(
            """
            SELECT public_profile_decided_at IS NOT NULL
            FROM profiles
            WHERE user_id = $1
            """,
            user_id,
        )
        return bool(value)

    async def list_achievements(self, user_id: int) -> list[PublicAchievement]:
        """Return active achievements to their owner regardless of profile visibility."""
        rows = await self.pool.fetch(
            """
            SELECT definition.slug, definition.title, definition.description,
                   definition.has_levels,
                   COALESCE(level.image_url, definition.image_url) AS image_url,
                   award.current_level AS level,
                   COALESCE(level.label, '') AS level_label,
                   award.reason,
                   award.awarded_at::text
            FROM achievement_awards AS award
            JOIN achievement_definitions AS definition
              ON definition.id = award.achievement_id
            LEFT JOIN achievement_levels AS level
              ON level.achievement_id = award.achievement_id
             AND level.level = award.current_level
            WHERE award.user_id = $1
              AND award.revoked_at IS NULL
              AND definition.status = 'published'
            ORDER BY award.awarded_at DESC, award.id DESC
            """,
            user_id,
        )
        return [PublicAchievement(**dict(row)) for row in rows]

    async def decide_visibility(
        self,
        *,
        user_id: int,
        public_profile: bool,
        source: ProfileVisibilitySource,
    ) -> PublicProfile:
        async with self.pool.acquire() as connection:
            async with connection.transaction():
                await connection.execute(
                    """
                    INSERT INTO profiles (
                        user_id, public_profile, public_profile_decided_at,
                        public_profile_decision_source
                    ) VALUES ($1, $2, CURRENT_TIMESTAMP, $3)
                    ON CONFLICT (user_id) DO UPDATE SET
                        public_profile = EXCLUDED.public_profile,
                        public_profile_decided_at = EXCLUDED.public_profile_decided_at,
                        public_profile_decision_source = EXCLUDED.public_profile_decision_source
                    """,
                    user_id,
                    public_profile,
                    source,
                )
                row = await connection.fetchrow(
                    """
                    SELECT public_name, fio, educational_group, bio, communication_topics,
                           looking_for, can_help_with,
                           mentor, is_alumni, public_profile,
                           public_profile_decided_at IS NOT NULL AS public_profile_decided,
                           public_achievements
                    FROM profiles WHERE user_id = $1
                    """,
                    user_id,
                )
        assert row is not None
        return PublicProfile(
            public_name=row["public_name"],
            fio=row["fio"],
            educational_group=row["educational_group"],
            bio=row["bio"],
            communication_topics=list(row["communication_topics"] or []),
            looking_for=list(row["looking_for"] or []),
            can_help_with=list(row["can_help_with"] or []),
            mentor=bool(row["mentor"]),
            is_alumni=bool(row["is_alumni"]),
            public_profile=bool(row["public_profile"]),
            public_profile_decided=bool(row["public_profile_decided"]),
            public_achievements=bool(row["public_achievements"]),
        )

    async def get_public(self, user_id: int) -> PublicMemberProfile | None:
        row = await self.pool.fetchrow(
            """
            SELECT user_account.id AS user_id,
                   COALESCE(NULLIF(btrim(profile.public_name), ''),
                            concat_ws(' ', user_account.first_name,
                                      user_account.last_name),
                            user_account.username,
                            user_account.id::text) AS display_name,
                   user_account.username, profile.educational_group,
                   profile.bio, profile.communication_topics,
                   profile.looking_for AS looking_for_keys,
                   profile.can_help_with AS can_help_with_keys,
                   COALESCE(profile.mentor, FALSE) AS mentor,
                   profile.public_achievements,
                   COALESCE((
                       SELECT array_agg(DISTINCT assignment.role ORDER BY assignment.role)
                       FROM community_role_assignments assignment
                       WHERE assignment.user_id = user_account.id
                         AND assignment.scope_type IN ('community', 'series', 'event')
                   ), '{}') AS community_roles
            FROM telegram_users user_account
            JOIN profiles profile ON profile.user_id = user_account.id
            WHERE user_account.id = $1
              AND profile.public_profile
              AND profile.public_profile_decided_at IS NOT NULL
            """,
            user_id,
        )
        if row is None:
            return None
        achievement_rows = []
        if row["public_achievements"]:
            achievement_rows = await self.pool.fetch(
                """
                SELECT definition.slug, definition.title, definition.description,
                       definition.has_levels,
                       COALESCE(level.image_url, definition.image_url) AS image_url,
                       award.current_level AS level,
                       COALESCE(level.label, '') AS level_label,
                       award.reason,
                       award.awarded_at::text
                FROM achievement_awards award
                JOIN achievement_definitions definition
                  ON definition.id = award.achievement_id
                LEFT JOIN achievement_levels level
                  ON level.achievement_id = award.achievement_id
                 AND level.level = award.current_level
                WHERE award.user_id = $1
                  AND award.revoked_at IS NULL
                  AND definition.status = 'published'
                  AND definition.visibility = 'public'
                ORDER BY award.awarded_at DESC
                """,
                user_id,
            )
        values = dict(row)
        values["communication_topics"] = list(values["communication_topics"] or [])
        values["looking_for"] = public_tags(
            values.pop("looking_for_keys", []), LOOKING_FOR_OPTIONS
        )
        values["can_help_with"] = public_tags(
            values.pop("can_help_with_keys", []), CAN_HELP_WITH_OPTIONS
        )
        values["community_roles"] = list(values["community_roles"] or [])
        values["achievements"] = [dict(item) for item in achievement_rows]
        values.pop("public_achievements", None)
        return PublicMemberProfile(**values)
