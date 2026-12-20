from __future__ import annotations

import json
from collections import defaultdict
from typing import List, Literal

import asyncpg

from community.achievements import (
    AchievementAward,
    AchievementAwardDetails,
    AchievementAwardHistory,
    AchievementCreate,
    AchievementLevel,
    AchievementUpdate,
    AchievementView,
    next_achievement_level,
)
from community.attendance import UserLookup


class PostgresAchievementRepository:
    def __init__(self, pool: asyncpg.Pool) -> None:
        self.pool = pool

    @staticmethod
    def _view(
        row: asyncpg.Record, levels: List[AchievementLevel]
    ) -> AchievementView:
        values = dict(row)
        rule = values.get("rule")
        if isinstance(rule, str):
            values["rule"] = json.loads(rule)
        values["levels"] = levels
        return AchievementView(**values)

    async def _levels_by_achievement(
        self, achievement_ids: List[int]
    ) -> dict[int, List[AchievementLevel]]:
        if not achievement_ids:
            return {}
        rows = await self.pool.fetch(
            """
            SELECT achievement_id, level, label, image_url
            FROM achievement_levels
            WHERE achievement_id = ANY($1::BIGINT[])
            ORDER BY achievement_id, level
            """,
            achievement_ids,
        )
        result: dict[int, List[AchievementLevel]] = defaultdict(list)
        for row in rows:
            result[int(row["achievement_id"])].append(
                AchievementLevel(
                    level=row["level"],
                    label=row["label"],
                    image_url=row["image_url"],
                )
            )
        return result

    async def list(self, community_id: int) -> List[AchievementView]:
        rows = await self.pool.fetch(
            "SELECT * FROM achievement_definitions WHERE community_id = $1 ORDER BY title",
            community_id,
        )
        levels = await self._levels_by_achievement([row["id"] for row in rows])
        return [self._view(row, levels.get(row["id"], [])) for row in rows]

    async def get(self, achievement_id: int) -> AchievementView | None:
        row = await self.pool.fetchrow(
            "SELECT * FROM achievement_definitions WHERE id = $1",
            achievement_id,
        )
        if row is None:
            return None
        levels = await self._levels_by_achievement([achievement_id])
        return self._view(row, levels.get(achievement_id, []))

    @staticmethod
    async def _replace_levels(
        connection: asyncpg.Connection | asyncpg.pool.PoolConnectionProxy,
        achievement_id: int,
        levels: List[AchievementLevel],
    ) -> None:
        await connection.execute(
            "DELETE FROM achievement_levels WHERE achievement_id = $1",
            achievement_id,
        )
        if levels:
            await connection.executemany(
                """
                INSERT INTO achievement_levels (achievement_id, level, label, image_url)
                VALUES ($1, $2, $3, $4)
                """,
                [
                    (achievement_id, level.level, level.label, level.image_url)
                    for level in levels
                ],
            )

    async def create(self, payload: AchievementCreate) -> AchievementView:
        levels = payload.levels or (
            [
                AchievementLevel(
                    level=1,
                    label="Первый уровень",
                    image_url=payload.image_url,
                )
            ]
            if payload.has_levels
            else []
        )
        first_image = (
            levels[0].image_url or payload.image_url
            if levels
            else payload.image_url
        )
        async with self.pool.acquire() as connection:
            async with connection.transaction():
                row = await connection.fetchrow(
                    """
                    INSERT INTO achievement_definitions (
                        community_id, slug, title, description, image_url, visibility,
                        award_mode, rule, status, has_levels
                    ) VALUES ($1, $2, $3, $4, $5, $6, $7, $8::jsonb, $9, $10)
                    RETURNING id
                    """,
                    payload.community_id,
                    payload.slug,
                    payload.title,
                    payload.description,
                    first_image,
                    payload.visibility,
                    payload.award_mode,
                    json.dumps(payload.rule),
                    payload.status,
                    payload.has_levels,
                )
                assert row is not None
                achievement_id = int(row["id"])
                await self._replace_levels(connection, achievement_id, levels)
        result = await self.get(achievement_id)
        assert result is not None
        return result

    async def update(
        self, achievement_id: int, payload: AchievementUpdate
    ) -> AchievementView | None:
        fields = payload.model_dump(exclude_unset=True)
        levels = fields.pop("levels", None)
        if levels is not None:
            parsed_levels = [AchievementLevel(**level) for level in levels]
            if parsed_levels:
                fields["image_url"] = parsed_levels[0].image_url
        else:
            parsed_levels = None

        async with self.pool.acquire() as connection:
            async with connection.transaction():
                existing = await connection.fetchrow(
                    """
                    SELECT has_levels, image_url
                    FROM achievement_definitions
                    WHERE id = $1
                    FOR UPDATE
                    """,
                    achievement_id,
                )
                if existing is None:
                    return None
                target_has_levels = bool(
                    fields.get("has_levels", existing["has_levels"])
                )
                if not target_has_levels:
                    highest_awarded = await connection.fetchval(
                        """
                        SELECT COALESCE(MAX(current_level), 0)
                        FROM achievement_awards
                        WHERE achievement_id = $1 AND revoked_at IS NULL
                        """,
                        achievement_id,
                    )
                    if int(highest_awarded or 0) > 1:
                        raise ValueError(
                            "Promoted achievement cannot be changed to level-free"
                        )
                    parsed_levels = []
                elif parsed_levels is None:
                    has_stored_levels = await connection.fetchval(
                        "SELECT EXISTS(SELECT 1 FROM achievement_levels WHERE achievement_id = $1)",
                        achievement_id,
                    )
                    if not has_stored_levels:
                        parsed_levels = [
                            AchievementLevel(
                                level=1,
                                label="Первый уровень",
                                image_url=fields.get(
                                    "image_url", existing["image_url"]
                                ),
                            )
                        ]
                        fields["image_url"] = parsed_levels[0].image_url
                elif not parsed_levels:
                    parsed_levels = [
                        AchievementLevel(
                            level=1,
                            label="Первый уровень",
                            image_url=fields.get("image_url", existing["image_url"]),
                        )
                    ]
                    fields["image_url"] = parsed_levels[0].image_url

                values: List[object] = [achievement_id]
                assignments: List[str] = []
                for field, value in fields.items():
                    values.append(json.dumps(value) if field == "rule" else value)
                    cast = "::jsonb" if field == "rule" else ""
                    assignments.append(f"{field} = ${len(values)}{cast}")
                if assignments:
                    assignments.append("updated_at = CURRENT_TIMESTAMP")
                    row = await connection.fetchrow(
                        f"UPDATE achievement_definitions SET {', '.join(assignments)} WHERE id = $1 RETURNING id",  # noqa: S608
                        *values,
                    )
                    if row is None:
                        return None
                elif not await connection.fetchval(
                    "SELECT 1 FROM achievement_definitions WHERE id = $1",
                    achievement_id,
                ):
                    return None

                if parsed_levels is not None:
                    highest_awarded = await connection.fetchval(
                        """
                        SELECT COALESCE(MAX(current_level), 0)
                        FROM achievement_awards
                        WHERE achievement_id = $1 AND revoked_at IS NULL
                        """,
                        achievement_id,
                    )
                    if target_has_levels and int(highest_awarded or 0) > len(parsed_levels):
                        raise ValueError(
                            "Levels already awarded to users cannot be removed"
                        )
                    await self._replace_levels(
                        connection, achievement_id, parsed_levels
                    )

        return await self.get(achievement_id)

    async def award(
        self,
        *,
        achievement_id: int,
        user_id: int,
        actor_id: int,
        reason: str,
    ) -> AchievementAward | None:
        async with self.pool.acquire() as connection:
            async with connection.transaction():
                definition = await connection.fetchrow(
                    """
                    SELECT id, title, image_url, status, has_levels
                    FROM achievement_definitions
                    WHERE id = $1
                    FOR UPDATE
                    """,
                    achievement_id,
                )
                if definition is None or definition["status"] != "published":
                    return None
                level_rows = await connection.fetch(
                    """
                    SELECT level, label, image_url
                    FROM achievement_levels
                    WHERE achievement_id = $1
                    ORDER BY level
                    """,
                    achievement_id,
                )
                levels = [int(item["level"]) for item in level_rows]
                has_levels = bool(definition["has_levels"])
                current = await connection.fetchrow(
                    """
                    SELECT id, current_level, revoked_at
                    FROM achievement_awards
                    WHERE achievement_id = $1 AND user_id = $2
                    FOR UPDATE
                    """,
                    achievement_id,
                    user_id,
                )
                active_level = (
                    int(current["current_level"])
                    if current is not None and current["revoked_at"] is None
                    else None
                )
                if not has_levels and active_level is not None:
                    raise ValueError("Achievement is already awarded")
                next_level = (
                    next_achievement_level(active_level, levels)
                    if has_levels
                    else 1
                )
                action: Literal["granted", "promoted"] = (
                    "granted" if active_level is None else "promoted"
                )
                if current is None:
                    award_row = await connection.fetchrow(
                        """
                        INSERT INTO achievement_awards (
                            achievement_id, user_id, awarded_by, reason,
                            current_level
                        ) VALUES ($1, $2, $3, $4, $5)
                        RETURNING id, awarded_at, revoked_at
                        """,
                        achievement_id,
                        user_id,
                        actor_id,
                        reason,
                        next_level,
                    )
                else:
                    award_row = await connection.fetchrow(
                        """
                        UPDATE achievement_awards
                        SET awarded_by = $2,
                            reason = $3,
                            current_level = $4,
                            awarded_at = CURRENT_TIMESTAMP,
                            revoked_at = NULL,
                            revoked_by = NULL
                        WHERE id = $1
                        RETURNING id, awarded_at, revoked_at
                        """,
                        current["id"],
                        actor_id,
                        reason,
                        next_level,
                    )
                assert award_row is not None
                await connection.execute(
                    """
                    INSERT INTO achievement_award_history (
                        award_id, action, level, reason, actor_id
                    ) VALUES ($1, $2, $3, $4, $5)
                    """,
                    award_row["id"],
                    action,
                    next_level,
                    reason,
                    actor_id,
                )
                current_level = (
                    next(
                        item
                        for item in level_rows
                        if int(item["level"]) == next_level
                    )
                    if has_levels
                    else None
                )
                return AchievementAward(
                    id=award_row["id"],
                    achievement_id=achievement_id,
                    user_id=user_id,
                    reason=reason,
                    action=action,
                    current_level=next_level,
                    max_level=max(levels) if has_levels else 0,
                    has_levels=has_levels,
                    achievement_title=definition["title"],
                    current_level_label=(
                        current_level["label"] if current_level is not None else ""
                    ),
                    current_image_url=(
                        current_level["image_url"] or definition["image_url"]
                        if current_level is not None
                        else definition["image_url"]
                    ),
                    awarded_at=award_row["awarded_at"],
                    revoked_at=award_row["revoked_at"],
                )

    async def list_user_awards(self, user_id: int) -> List[AchievementAwardDetails]:
        rows = await self.pool.fetch(
            """
            SELECT award.id, award.achievement_id, award.user_id, award.reason,
                   award.current_level, award.awarded_at, award.revoked_at,
                   definition.title AS achievement_title,
                   definition.has_levels,
                   COALESCE(level.label, '') AS current_level_label,
                   COALESCE(level.image_url, definition.image_url) AS current_image_url,
                   CASE WHEN definition.has_levels THEN
                       (SELECT MAX(item.level)
                        FROM achievement_levels AS item
                        WHERE item.achievement_id = definition.id)
                   ELSE 0 END AS max_level
            FROM achievement_awards AS award
            JOIN achievement_definitions AS definition
              ON definition.id = award.achievement_id
            LEFT JOIN achievement_levels AS level
              ON level.achievement_id = award.achievement_id
             AND level.level = award.current_level
            WHERE award.user_id = $1
              AND award.revoked_at IS NULL
            ORDER BY award.awarded_at DESC, award.id DESC
            """,
            user_id,
        )
        award_ids = [int(row["id"]) for row in rows]
        history_by_award: dict[int, List[AchievementAwardHistory]] = defaultdict(list)
        if award_ids:
            history_rows = await self.pool.fetch(
                """
                SELECT history.id, history.award_id, history.action,
                       history.level, history.reason, history.actor_id,
                       COALESCE(NULLIF(btrim(profile.public_name), ''),
                                concat_ws(' ', actor.first_name, actor.last_name),
                                actor.username) AS actor_name,
                       history.created_at
                FROM achievement_award_history AS history
                LEFT JOIN telegram_users AS actor ON actor.id = history.actor_id
                LEFT JOIN profiles AS profile ON profile.user_id = actor.id
                WHERE history.award_id = ANY($1::BIGINT[])
                ORDER BY history.created_at DESC, history.id DESC
                """,
                award_ids,
            )
            for item in history_rows:
                values = dict(item)
                award_id = int(values.pop("award_id"))
                history_by_award[award_id].append(AchievementAwardHistory(**values))
        return [
            AchievementAwardDetails(
                **dict(row),
                action="promoted" if int(row["current_level"]) > 1 else "granted",
                history=history_by_award.get(int(row["id"]), []),
            )
            for row in rows
        ]

    async def search_users(self, query: str, limit: int = 20) -> List[UserLookup]:
        normalized = query.strip().lstrip("@")
        if not normalized:
            return []
        rows = await self.pool.fetch(
            """
            SELECT user_account.id,
                   COALESCE(NULLIF(profile.fio, ''),
                            concat_ws(' ', user_account.first_name,
                                      user_account.last_name),
                            user_account.username,
                            user_account.id::text) AS display_name,
                   user_account.username, profile.educational_group
            FROM telegram_users AS user_account
            LEFT JOIN profiles AS profile ON profile.user_id = user_account.id
            WHERE user_account.id::text = $1
               OR COALESCE(user_account.username, '') ILIKE '%' || $1 || '%'
               OR COALESCE(user_account.first_name, '') ILIKE '%' || $1 || '%'
               OR COALESCE(user_account.last_name, '') ILIKE '%' || $1 || '%'
               OR COALESCE(profile.fio, '') ILIKE '%' || $1 || '%'
               OR COALESCE(profile.educational_group, '') ILIKE '%' || $1 || '%'
            ORDER BY
                CASE WHEN user_account.id::text = $1 THEN 0 ELSE 1 END,
                display_name
            LIMIT $2
            """,
            normalized,
            limit,
        )
        return [UserLookup(**dict(row)) for row in rows]

    async def revoke(self, award_id: int, actor_id: int) -> bool:
        async with self.pool.acquire() as connection:
            async with connection.transaction():
                award = await connection.fetchrow(
                    """
                    SELECT id, current_level
                    FROM achievement_awards
                    WHERE id = $1 AND revoked_at IS NULL
                    FOR UPDATE
                    """,
                    award_id,
                )
                if award is None:
                    return False
                await connection.execute(
                    """
                    UPDATE achievement_awards
                    SET revoked_at = CURRENT_TIMESTAMP,
                        revoked_by = $2
                    WHERE id = $1
                    """,
                    award_id,
                    actor_id,
                )
                await connection.execute(
                    """
                    INSERT INTO achievement_award_history (
                        award_id, action, level, actor_id
                    ) VALUES ($1, 'revoked', $2, $3)
                    """,
                    award_id,
                    award["current_level"],
                    actor_id,
                )
                return True

    async def get_award_community_id(self, award_id: int) -> int | None:
        return await self.pool.fetchval(
            """
            SELECT definition.community_id
            FROM achievement_awards award
            JOIN achievement_definitions definition
              ON definition.id = award.achievement_id
            WHERE award.id = $1
            """,
            award_id,
        )
