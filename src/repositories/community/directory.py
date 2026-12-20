from __future__ import annotations

import asyncpg

from community.collaboration import (
    CAN_HELP_WITH_OPTIONS,
    LOOKING_FOR_OPTIONS,
    CollaborationFacet,
    CollaborationFacets,
    public_tags,
)
from community.directory import (
    AdminClubPageMember,
    ClubMemberCandidate,
    ClubMemberUpsert,
    ClubPageMember,
    ClubPosition,
    PublicMemberProfile,
    PublicMemberSummary,
)


DISPLAY_NAME_SQL = """
COALESCE(
    NULLIF(btrim(profile.public_name), ''),
    NULLIF(concat_ws(' ', user_account.first_name, user_account.last_name), ''),
    user_account.username,
    user_account.id::text
)
"""


class PostgresDirectoryRepository:
    def __init__(self, pool: asyncpg.Pool) -> None:
        self.pool = pool

    async def _positions(self, user_ids: list[int]) -> dict[int, list[ClubPosition]]:
        if not user_ids:
            return {}
        rows = await self.pool.fetch(
            """
            SELECT member.user_id, club.id AS club_id, club.slug AS club_slug,
                   club.title AS club_title, member.title, club.logo_url
            FROM club_page_members AS member
            JOIN clubs AS club ON club.id = member.club_id
            WHERE member.user_id = ANY($1::bigint[])
              AND club.lifecycle_status <> 'archived'
            ORDER BY member.user_id, member.sort_order, member.id
            """,
            user_ids,
        )
        result: dict[int, list[ClubPosition]] = {}
        for row in rows:
            result.setdefault(int(row["user_id"]), []).append(
                ClubPosition(
                    club_id=row["club_id"],
                    club_slug=row["club_slug"],
                    club_title=row["club_title"],
                    title=row["title"],
                    logo_url=row["logo_url"],
                )
            )
        return result

    async def search_public(
        self,
        *,
        query: str,
        viewer_user_id: int,
        looking_for: str = "",
        can_help_with: str = "",
        limit: int = 30,
    ) -> list[PublicMemberSummary]:
        normalized = query.strip().lstrip("@").lower()
        rows = await self.pool.fetch(
            f"""
            SELECT user_account.id AS user_id,
                   {DISPLAY_NAME_SQL} AS display_name,
                   user_account.username, user_account.photo_url,
                   profile.educational_group, profile.bio,
                   profile.looking_for AS looking_for_keys,
                   profile.can_help_with AS can_help_with_keys,
                   ARRAY(
                       SELECT DISTINCT topic
                       FROM unnest(
                           COALESCE(profile.communication_topics, '{{}}')
                           || COALESCE(profile.majors, '{{}}')
                           || COALESCE(profile.skills, '{{}}')
                       ) AS topic
                       WHERE trim(topic) <> ''
                       ORDER BY topic
                   ) AS communication_topics,
                   COALESCE(profile.mentor, FALSE) AS mentor
            FROM telegram_users AS user_account
            JOIN profiles AS profile ON profile.user_id = user_account.id
            WHERE profile.public_profile = TRUE
              AND profile.public_profile_decided_at IS NOT NULL
              AND EXISTS (
                  SELECT 1
                  FROM personal_data_consents AS pdc
                  WHERE pdc.user_id = user_account.id
                    AND pdc.revoked_at IS NULL
              )
              AND user_account.id <> $2
              AND ($4 = '' OR profile.looking_for @> ARRAY[$4]::TEXT[])
              AND ($5 = '' OR profile.can_help_with @> ARRAY[$5]::TEXT[])
              AND (
                  $1 = ''
                  OR user_account.id::text = $1
                  OR COALESCE(user_account.username, '') ILIKE '%' || $1 || '%'
                  OR {DISPLAY_NAME_SQL} ILIKE '%' || $1 || '%'
                  OR COALESCE(profile.educational_group, '') ILIKE '%' || $1 || '%'
                  OR COALESCE(profile.bio, '') ILIKE '%' || $1 || '%'
                  OR array_to_string(profile.communication_topics, ' ') ILIKE '%' || $1 || '%'
                  OR array_to_string(profile.majors, ' ') ILIKE '%' || $1 || '%'
                  OR array_to_string(profile.skills, ' ') ILIKE '%' || $1 || '%'
                  OR array_to_string(profile.looking_for, ' ') ILIKE '%' || $1 || '%'
                  OR array_to_string(profile.can_help_with, ' ') ILIKE '%' || $1 || '%'
                  OR EXISTS (
                      SELECT 1
                      FROM club_page_members AS position
                      JOIN clubs AS club ON club.id = position.club_id
                      WHERE position.user_id = user_account.id
                        AND (position.title ILIKE '%' || $1 || '%'
                             OR club.title ILIKE '%' || $1 || '%')
                  )
              )
            ORDER BY
                CASE WHEN lower(COALESCE(user_account.username, '')) = $1 THEN 0 ELSE 1 END,
                display_name
            LIMIT $3
            """,
            normalized,
            viewer_user_id,
            limit,
            looking_for,
            can_help_with,
        )
        positions = await self._positions([int(row["user_id"]) for row in rows])
        result: list[PublicMemberSummary] = []
        for row in rows:
            values = dict(row)
            values["communication_topics"] = list(
                values["communication_topics"] or []
            )
            values["looking_for"] = public_tags(
                values.pop("looking_for_keys", []), LOOKING_FOR_OPTIONS
            )
            values["can_help_with"] = public_tags(
                values.pop("can_help_with_keys", []), CAN_HELP_WITH_OPTIONS
            )
            values["club_positions"] = positions.get(int(row["user_id"]), [])
            result.append(PublicMemberSummary(**values))
        return result

    async def collaboration_facets(self, viewer_user_id: int) -> CollaborationFacets:
        rows = await self.pool.fetch(
            """
            SELECT facet.kind, facet.tag, count(*)::integer AS count
            FROM profiles AS profile
            JOIN telegram_users AS user_account ON user_account.id = profile.user_id
            CROSS JOIN LATERAL (
                SELECT 'looking_for'::text AS kind, tag
                FROM unnest(profile.looking_for) AS tag
                UNION ALL
                SELECT 'can_help_with'::text AS kind, tag
                FROM unnest(profile.can_help_with) AS tag
            ) AS facet
            WHERE profile.public_profile = TRUE
              AND profile.public_profile_decided_at IS NOT NULL
              AND EXISTS (
                  SELECT 1
                  FROM personal_data_consents AS pdc
                  WHERE pdc.user_id = user_account.id
                    AND pdc.revoked_at IS NULL
              )
              AND user_account.id <> $1
            GROUP BY facet.kind, facet.tag
            """,
            viewer_user_id,
        )
        counts = {
            (str(row["kind"]), str(row["tag"])): int(row["count"])
            for row in rows
        }
        return CollaborationFacets(
            looking_for=[
                CollaborationFacet(
                    key=key,
                    label=label,
                    count=counts.get(("looking_for", key), 0),
                )
                for key, label in LOOKING_FOR_OPTIONS.items()
            ],
            can_help_with=[
                CollaborationFacet(
                    key=key,
                    label=label,
                    count=counts.get(("can_help_with", key), 0),
                )
                for key, label in CAN_HELP_WITH_OPTIONS.items()
            ],
        )

    async def get_public(self, user_id: int) -> PublicMemberProfile | None:
        row = await self.pool.fetchrow(
            f"""
            SELECT user_account.id AS user_id,
                   {DISPLAY_NAME_SQL} AS display_name,
                   user_account.username, user_account.photo_url,
                   profile.educational_group, profile.bio,
                   profile.looking_for AS looking_for_keys,
                   profile.can_help_with AS can_help_with_keys,
                   ARRAY(
                       SELECT DISTINCT topic
                       FROM unnest(
                           COALESCE(profile.communication_topics, '{{}}')
                           || COALESCE(profile.majors, '{{}}')
                           || COALESCE(profile.skills, '{{}}')
                       ) AS topic
                       WHERE trim(topic) <> ''
                       ORDER BY topic
                   ) AS communication_topics,
                   COALESCE(profile.mentor, FALSE) AS mentor,
                   profile.public_achievements,
                   COALESCE((
                       SELECT array_agg(DISTINCT assignment.role ORDER BY assignment.role)
                       FROM community_role_assignments AS assignment
                       WHERE assignment.user_id = user_account.id
                         AND assignment.scope_type IN ('community', 'series', 'event', 'club')
                   ), '{{}}') AS community_roles
            FROM telegram_users AS user_account
            JOIN profiles AS profile ON profile.user_id = user_account.id
            WHERE user_account.id = $1
              AND profile.public_profile = TRUE
              AND profile.public_profile_decided_at IS NOT NULL
              AND EXISTS (
                  SELECT 1
                  FROM personal_data_consents AS pdc
                  WHERE pdc.user_id = user_account.id
                    AND pdc.revoked_at IS NULL
              )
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
                FROM achievement_awards AS award
                JOIN achievement_definitions AS definition
                  ON definition.id = award.achievement_id
                LEFT JOIN achievement_levels AS level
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
        positions = await self._positions([user_id])
        values = dict(row)
        values["communication_topics"] = list(values["communication_topics"] or [])
        values["looking_for"] = public_tags(
            values.pop("looking_for_keys", []), LOOKING_FOR_OPTIONS
        )
        values["can_help_with"] = public_tags(
            values.pop("can_help_with_keys", []), CAN_HELP_WITH_OPTIONS
        )
        values["community_roles"] = list(values["community_roles"] or [])
        values["club_positions"] = positions.get(user_id, [])
        values["achievements"] = [dict(item) for item in achievement_rows]
        values.pop("public_achievements", None)
        return PublicMemberProfile(**values)

    async def list_public_club_members(self, club_id: int) -> list[ClubPageMember]:
        rows = await self.pool.fetch(
            f"""
            SELECT user_account.id AS user_id,
                   {DISPLAY_NAME_SQL} AS display_name,
                   user_account.username, user_account.photo_url,
                   profile.educational_group, member.title, member.sort_order
            FROM club_page_members AS member
            JOIN telegram_users AS user_account ON user_account.id = member.user_id
            JOIN profiles AS profile ON profile.user_id = user_account.id
            WHERE member.club_id = $1
              AND profile.public_profile = TRUE
              AND profile.public_profile_decided_at IS NOT NULL
              AND EXISTS (
                  SELECT 1
                  FROM personal_data_consents AS pdc
                  WHERE pdc.user_id = user_account.id
                    AND pdc.revoked_at IS NULL
              )
            ORDER BY member.sort_order, member.id
            """,
            club_id,
        )
        return [ClubPageMember(**dict(row)) for row in rows]

    async def club_community_id(self, club_id: int) -> int | None:
        value = await self.pool.fetchval(
            "SELECT community_id FROM clubs WHERE id = $1 AND lifecycle_status <> 'archived'",
            club_id,
        )
        return int(value) if value is not None else None

    async def list_admin_club_members(self, club_id: int) -> list[AdminClubPageMember]:
        rows = await self.pool.fetch(
            f"""
            SELECT member.id AS assignment_id, user_account.id AS user_id,
                   {DISPLAY_NAME_SQL} AS display_name,
                   user_account.username, user_account.photo_url,
                   profile.educational_group, member.title, member.sort_order,
                   COALESCE(profile.public_profile, FALSE) AS public_profile,
                   profile.public_profile_decided_at IS NOT NULL AS visibility_decided
            FROM club_page_members AS member
            JOIN telegram_users AS user_account ON user_account.id = member.user_id
            LEFT JOIN profiles AS profile ON profile.user_id = user_account.id
            WHERE member.club_id = $1
            ORDER BY member.sort_order, member.id
            """,
            club_id,
        )
        return [AdminClubPageMember(**dict(row)) for row in rows]

    async def search_candidates(
        self, *, query: str, limit: int = 15
    ) -> list[ClubMemberCandidate]:
        normalized = query.strip().lstrip("@").lower()
        if not normalized or (not normalized.isdigit() and len(normalized) < 3):
            return []
        bounded_limit = max(1, min(limit, 15))
        rows = await self.pool.fetch(
            f"""
            SELECT user_account.id AS user_id,
                   {DISPLAY_NAME_SQL} AS display_name,
                   user_account.username, user_account.photo_url,
                   profile.educational_group,
                   COALESCE(profile.public_profile, FALSE) AS public_profile,
                   profile.public_profile_decided_at IS NOT NULL AS visibility_decided
            FROM telegram_users AS user_account
            LEFT JOIN profiles AS profile ON profile.user_id = user_account.id
            WHERE EXISTS (
                SELECT 1
                FROM personal_data_consents AS pdc
                WHERE pdc.user_id = user_account.id
                  AND pdc.revoked_at IS NULL
            )
              AND (
                  user_account.id::text = $1
                  OR (
                      char_length($1) >= 3
                      AND (
                          COALESCE(user_account.username, '') ILIKE '%' || $1 || '%'
                          OR COALESCE(user_account.first_name, '') ILIKE '%' || $1 || '%'
                          OR COALESCE(user_account.last_name, '') ILIKE '%' || $1 || '%'
                          OR COALESCE(profile.fio, '') ILIKE '%' || $1 || '%'
                          OR COALESCE(profile.educational_group, '') ILIKE '%' || $1 || '%'
                      )
                  )
              )
            ORDER BY CASE WHEN user_account.id::text = $1 THEN 0 ELSE 1 END,
                     display_name
            LIMIT $2
            """,
            normalized,
            bounded_limit,
        )
        return [ClubMemberCandidate(**dict(row)) for row in rows]

    async def upsert_club_member(
        self,
        *,
        club_id: int,
        payload: ClubMemberUpsert,
        actor_id: int,
    ) -> AdminClubPageMember:
        async with self.pool.acquire() as connection:
            async with connection.transaction():
                exists = await connection.fetchval(
                    "SELECT EXISTS(SELECT 1 FROM telegram_users WHERE id = $1)",
                    payload.user_id,
                )
                if not exists:
                    raise ValueError("user not found in the bot database")
                await connection.execute(
                    """
                    INSERT INTO profiles (user_id) VALUES ($1)
                    ON CONFLICT (user_id) DO NOTHING
                    """,
                    payload.user_id,
                )
                await connection.execute(
                    """
                    INSERT INTO club_page_members (
                        club_id, user_id, title, sort_order, created_by
                    ) VALUES ($1, $2, $3, $4, $5)
                    ON CONFLICT (club_id, user_id) DO UPDATE SET
                        title = EXCLUDED.title,
                        sort_order = EXCLUDED.sort_order,
                        updated_at = CURRENT_TIMESTAMP
                    """,
                    club_id,
                    payload.user_id,
                    payload.title.strip(),
                    payload.sort_order,
                    actor_id,
                )
        members = await self.list_admin_club_members(club_id)
        return next(member for member in members if member.user_id == payload.user_id)

    async def remove_club_member(self, *, club_id: int, user_id: int) -> bool:
        result = await self.pool.execute(
            "DELETE FROM club_page_members WHERE club_id = $1 AND user_id = $2",
            club_id,
            user_id,
        )
        return result == "DELETE 1"
