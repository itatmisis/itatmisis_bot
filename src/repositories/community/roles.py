from __future__ import annotations

import asyncpg

from community.roles import (
    AdminUserSummary,
    RoleAssignmentView,
    RoleGrant,
    RoleReviewStatus,
)


def _role(row: asyncpg.Record) -> RoleAssignmentView:
    return RoleAssignmentView(
        id=row["id"],
        user_id=row["user_id"],
        role=row["role"],
        scope_type=row["scope_type"],
        scope_id=row["scope_id"],
        granted_by=row["granted_by"],
    )


class PostgresRoleRepository:
    def __init__(self, pool: asyncpg.Pool) -> None:
        self.pool = pool

    async def search_users(self, query: str, limit: int = 30) -> list[AdminUserSummary]:
        normalized = query.strip().lstrip("@").lower()
        rows = await self.pool.fetch(
            """
            SELECT
                tg.id,
                COALESCE(NULLIF(profile.fio, ''),
                    NULLIF(concat_ws(' ', tg.first_name, tg.last_name), ''),
                    tg.username, tg.id::text) AS display_name,
                tg.username,
                tg.photo_url,
                profile.educational_group,
                COALESCE(tg.is_admin, FALSE) AS is_bot_admin
            FROM telegram_users tg
            LEFT JOIN profiles profile ON profile.user_id = tg.id
            WHERE (
                    $1 = ''
                    AND (
                        tg.is_admin = TRUE
                        OR EXISTS (
                            SELECT 1 FROM community_role_assignments cra
                            WHERE cra.user_id = tg.id
                        )
                        OR EXISTS (
                            SELECT 1 FROM admin_rights_users aru
                            WHERE aru.user_id = tg.id
                        )
                    )
                )
               OR (
                    $1 <> ''
                    AND (
                        tg.id::text = $1
                        OR COALESCE(tg.username, '') ILIKE '%' || $1 || '%'
                        OR COALESCE(tg.first_name, '') ILIKE '%' || $1 || '%'
                        OR COALESCE(tg.last_name, '') ILIKE '%' || $1 || '%'
                        OR COALESCE(profile.fio, '') ILIKE '%' || $1 || '%'
                        OR COALESCE(profile.educational_group, '') ILIKE '%' || $1 || '%'
                    )
                )
            ORDER BY CASE WHEN tg.id::text = $1 THEN 0 ELSE 1 END, display_name
            LIMIT $2
            """,
            normalized,
            100 if not normalized else limit,
        )
        if not rows:
            return []
        user_ids = [row["id"] for row in rows]
        role_rows = await self.pool.fetch(
            """
            SELECT id, user_id, role, scope_type, scope_id, granted_by
            FROM community_role_assignments
            WHERE user_id = ANY($1::bigint[])
            ORDER BY id
            """,
            user_ids,
        )
        by_user: dict[int, list[RoleAssignmentView]] = {}
        for role_row in role_rows:
            by_user.setdefault(role_row["user_id"], []).append(_role(role_row))
        right_rows = await self.pool.fetch(
            """
            SELECT aru.user_id, ar.name
            FROM admin_rights_users aru
            JOIN admin_rights ar ON ar.id = aru.right_id
            WHERE aru.user_id = ANY($1::bigint[])
            ORDER BY ar.name
            """,
            user_ids,
        )
        rights_by_user: dict[int, list[str]] = {}
        for right_row in right_rows:
            rights_by_user.setdefault(right_row["user_id"], []).append(
                right_row["name"]
            )
        return [
            AdminUserSummary(
                **dict(row),
                legacy_rights=rights_by_user.get(row["id"], []),
                roles=by_user.get(row["id"], []),
            )
            for row in rows
        ]

    async def get(self, assignment_id: int) -> RoleAssignmentView | None:
        row = await self.pool.fetchrow(
            """
            SELECT id, user_id, role, scope_type, scope_id, granted_by
            FROM community_role_assignments
            WHERE id = $1
            """,
            assignment_id,
        )
        return _role(row) if row is not None else None

    async def export_assignments(
        self,
        *,
        scope_type: str | None = None,
        scope_id: int | None = None,
    ) -> list[dict[str, object]]:
        rows = await self.pool.fetch(
            """
            SELECT assignment.id, assignment.user_id,
                   COALESCE(NULLIF(profile.fio, ''),
                       NULLIF(concat_ws(' ', tg.first_name, tg.last_name), ''),
                       tg.username, tg.id::text) AS display_name,
                   tg.username, assignment.role, assignment.scope_type,
                   assignment.scope_id, assignment.granted_by
            FROM community_role_assignments AS assignment
            JOIN telegram_users AS tg ON tg.id = assignment.user_id
            LEFT JOIN profiles AS profile ON profile.user_id = tg.id
            WHERE ($1::text IS NULL OR assignment.scope_type = $1)
              AND ($2::bigint IS NULL OR assignment.scope_id = $2)
            ORDER BY assignment.scope_type, assignment.scope_id NULLS FIRST,
                     assignment.role, display_name
            """,
            scope_type,
            scope_id,
        )
        return [dict(row) for row in rows]

    async def review_status(self, *, community_id: int) -> RoleReviewStatus:
        count = await self.pool.fetchval(
            """
            SELECT count(*)
            FROM community_role_assignments AS assignment
            WHERE assignment.scope_type = 'platform'
               OR (assignment.scope_type = 'community' AND assignment.scope_id = $1)
               OR (assignment.scope_type = 'campaign' AND EXISTS (
                    SELECT 1 FROM campaigns
                    WHERE id = assignment.scope_id AND community_id = $1
               ))
               OR (assignment.scope_type = 'series' AND EXISTS (
                    SELECT 1 FROM event_series
                    WHERE id = assignment.scope_id AND community_id = $1
               ))
               OR (assignment.scope_type = 'event' AND EXISTS (
                    SELECT 1 FROM events
                    WHERE id = assignment.scope_id AND community_id = $1
               ))
               OR (assignment.scope_type = 'club' AND EXISTS (
                    SELECT 1 FROM clubs
                    WHERE id = assignment.scope_id AND community_id = $1
               ))
            """,
            community_id,
        )
        review = await self.pool.fetchrow(
            """
            SELECT reviewed_at, reviewed_by, note
            FROM role_access_reviews
            WHERE community_id = $1
            ORDER BY reviewed_at DESC, id DESC
            LIMIT 1
            """,
            community_id,
        )
        return RoleReviewStatus(
            community_id=community_id,
            active_assignment_count=int(count),
            last_reviewed_at=review["reviewed_at"] if review else None,
            last_reviewed_by=review["reviewed_by"] if review else None,
            last_review_note=review["note"] if review else "",
        )

    async def record_review(
        self,
        *,
        community_id: int,
        actor_id: int,
        note: str,
    ) -> RoleReviewStatus:
        status = await self.review_status(community_id=community_id)
        await self.pool.execute(
            """
            INSERT INTO role_access_reviews (
                community_id, reviewed_by, active_assignment_count, note
            ) VALUES ($1, $2, $3, $4)
            """,
            community_id,
            actor_id,
            status.active_assignment_count,
            note.strip(),
        )
        return await self.review_status(community_id=community_id)

    async def grant(self, payload: RoleGrant, actor_id: int) -> RoleAssignmentView:
        async with self.pool.acquire() as connection:
            async with connection.transaction():
                target = await connection.fetchrow(
                    "SELECT is_admin FROM telegram_users WHERE id = $1 FOR UPDATE",
                    payload.user_id,
                )
                if target is None:
                    raise ValueError("user not found in the bot database")
                conflicting_role = await connection.fetchval(
                    """
                    SELECT EXISTS (
                        SELECT 1 FROM community_role_assignments
                        WHERE user_id = $1
                          AND (role = 'external_consultant') <> ($2 = 'external_consultant')
                    )
                    """,
                    payload.user_id,
                    payload.role,
                )
                if conflicting_role:
                    raise ValueError("Роль внешнего консультанта нельзя совмещать с другими ролями")
                if payload.role == "external_consultant" and (
                    target["is_admin"] or await connection.fetchval(
                        "SELECT EXISTS (SELECT 1 FROM ac_access WHERE user_id = $1)",
                        payload.user_id,
                    )
                ):
                    raise ValueError("Внешнему консультанту нужна учётная запись без прав администратора или комиссии")
                if payload.scope_type != "platform":
                    table = {
                        "community": "communities",
                        "campaign": "campaigns",
                        "series": "event_series",
                        "event": "events",
                        "club": "clubs",
                    }[payload.scope_type]
                    scope_exists = await connection.fetchval(
                        f"SELECT EXISTS (SELECT 1 FROM {table} WHERE id = $1)",
                        payload.scope_id,
                    )
                    if not scope_exists:
                        raise ValueError("role scope does not exist")
                row = await connection.fetchrow(
                    """
                    INSERT INTO community_role_assignments (
                        user_id, role, scope_type, scope_id, granted_by
                    )
                    VALUES ($1, $2, $3, $4, $5)
                    ON CONFLICT (
                        user_id, role, scope_type, (COALESCE(scope_id, 0))
                    ) DO UPDATE SET granted_by = EXCLUDED.granted_by
                    RETURNING id, user_id, role, scope_type, scope_id, granted_by
                    """,
                    payload.user_id,
                    payload.role,
                    payload.scope_type,
                    payload.scope_id,
                    actor_id,
                )
        assert row is not None
        return _role(row)

    async def revoke(self, assignment_id: int) -> RoleAssignmentView | None:
        async with self.pool.acquire() as connection:
            async with connection.transaction():
                row = await connection.fetchrow(
                    """
                    SELECT id, user_id, role, scope_type, scope_id, granted_by
                    FROM community_role_assignments
                    WHERE id = $1
                    FOR UPDATE
                    """,
                    assignment_id,
                )
                if row is None:
                    return None
                if row["role"] == "owner":
                    owner_count = await connection.fetchval(
                        """
                        SELECT count(*)
                        FROM community_role_assignments
                        WHERE role = 'owner' AND scope_type = 'platform'
                        """
                    )
                    if owner_count <= 1:
                        raise ValueError("cannot revoke the last platform owner")
                await connection.execute(
                    "DELETE FROM community_role_assignments WHERE id = $1",
                    assignment_id,
                )
        return _role(row)

    async def revoke_legacy_right(self, user_id: int, right_name: str) -> bool:
        async with self.pool.acquire() as connection:
            async with connection.transaction():
                removed = await connection.fetchval(
                    """
                    DELETE FROM admin_rights_users AS assignment
                    USING admin_rights AS right_definition
                    WHERE assignment.user_id = $1
                      AND assignment.right_id = right_definition.id
                      AND right_definition.name = $2
                    RETURNING assignment.id
                    """,
                    user_id,
                    right_name,
                )
                if removed is None:
                    return False
                has_rights = await connection.fetchval(
                    """
                    SELECT EXISTS(
                        SELECT 1 FROM admin_rights_users WHERE user_id = $1
                    )
                    """,
                    user_id,
                )
                if not has_rights:
                    await connection.execute(
                        "UPDATE telegram_users SET is_admin = FALSE WHERE id = $1",
                        user_id,
                    )
                return True

    async def revoke_legacy_admin(self, user_id: int) -> dict[str, object] | None:
        async with self.pool.acquire() as connection:
            async with connection.transaction():
                user = await connection.fetchrow(
                    """
                    SELECT id, COALESCE(is_admin, FALSE) AS is_admin
                    FROM telegram_users
                    WHERE id = $1
                    FOR UPDATE
                    """,
                    user_id,
                )
                if user is None:
                    return None
                rights = await connection.fetch(
                    """
                    SELECT right_definition.name
                    FROM admin_rights_users AS assignment
                    JOIN admin_rights AS right_definition
                      ON right_definition.id = assignment.right_id
                    WHERE assignment.user_id = $1
                    ORDER BY right_definition.name
                    """,
                    user_id,
                )
                await connection.execute(
                    "DELETE FROM admin_rights_users WHERE user_id = $1",
                    user_id,
                )
                await connection.execute(
                    "UPDATE telegram_users SET is_admin = FALSE WHERE id = $1",
                    user_id,
                )
                return {
                    "was_admin": bool(user["is_admin"]),
                    "rights": [row["name"] for row in rights],
                }
