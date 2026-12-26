from __future__ import annotations

import asyncpg

from community.notifications import NotificationOccurrence


class PostgresNotificationRepository:
    def __init__(self, pool: asyncpg.Pool) -> None:
        self.pool = pool

    async def get_occurrence(self, occurrence_id: int) -> NotificationOccurrence | None:
        row = await self.pool.fetchrow(
            """
            SELECT occurrence.id, event.id AS event_id, event.series_id,
                   event.title, occurrence.starts_at, occurrence.place_name,
                   occurrence.status, occurrence.change_note, occurrence.updated_at
            FROM event_occurrences AS occurrence
            JOIN events AS event ON event.id = occurrence.event_id
            WHERE occurrence.id = $1
              AND NOT event.hidden_from_public
            """,
            occurrence_id,
        )
        return NotificationOccurrence(**dict(row)) if row is not None else None

    async def get_occurrences_by_ids(
        self,
        occurrence_ids: list[int],
    ) -> dict[int, NotificationOccurrence]:
        unique_ids = sorted(set(occurrence_ids))
        if not unique_ids:
            return {}
        rows = await self.pool.fetch(
            """
            SELECT occurrence.id, event.id AS event_id, event.series_id,
                   event.title, occurrence.starts_at, occurrence.place_name,
                   occurrence.status, occurrence.change_note, occurrence.updated_at
            FROM event_occurrences AS occurrence
            JOIN events AS event ON event.id = occurrence.event_id
            WHERE occurrence.id = ANY($1::bigint[])
              AND NOT event.hidden_from_public
            """,
            unique_ids,
        )
        return {
            int(row["id"]): NotificationOccurrence(**dict(row))
            for row in rows
        }

    async def get_occurrence_recipients(
        self,
        occurrence_id: int,
        *,
        include_hidden: bool = False,
    ) -> list[int]:
        rows = await self.pool.fetch(
            """
            WITH occurrence_event AS (
                SELECT event.id AS event_id, event.series_id
                FROM event_occurrences occurrence
                JOIN events event ON event.id = occurrence.event_id
                WHERE occurrence.id = $1
                  AND ($2 OR NOT event.hidden_from_public)
            ), recipients AS (
                SELECT plan.user_id
                FROM event_plans plan
                WHERE plan.occurrence_id = $1 AND plan.reminder_enabled
                UNION
                SELECT application.user_id
                FROM event_applications application
                JOIN occurrence_event scope ON scope.event_id = application.event_id
                WHERE application.status = 'approved'
                UNION
                SELECT member.user_id
                FROM event_applications application
                JOIN event_team_members member ON member.team_id = application.team_id
                JOIN occurrence_event scope ON scope.event_id = application.event_id
                WHERE application.status = 'approved'
                UNION
                SELECT subscription.user_id
                FROM content_subscriptions subscription
                JOIN occurrence_event scope
                  ON subscription.target_type = 'series'
                 AND subscription.target_id = scope.series_id
                WHERE subscription.notifications_enabled
            )
            SELECT user_id FROM recipients ORDER BY user_id
            """,
            occurrence_id,
            include_hidden,
        )
        return [row["user_id"] for row in rows]

    async def get_series_occurrences(
        self,
        series_id: int,
        *,
        include_hidden: bool = False,
    ) -> list[int]:
        rows = await self.pool.fetch(
            """
            SELECT occurrence.id
            FROM event_occurrences occurrence
            JOIN events event ON event.id = occurrence.event_id
            WHERE event.series_id = $1
              AND ($2 OR NOT event.hidden_from_public)
              AND event.status = 'published'
              AND occurrence.status <> 'cancelled'
              AND occurrence.starts_at > CURRENT_TIMESTAMP
            ORDER BY occurrence.starts_at
            """,
            series_id,
            include_hidden,
        )
        return [row["id"] for row in rows]

    async def get_event_occurrences(
        self,
        event_id: int,
        *,
        include_hidden: bool = False,
    ) -> list[int]:
        rows = await self.pool.fetch(
            """
            SELECT occurrence.id
            FROM event_occurrences AS occurrence
            JOIN events AS event ON event.id = occurrence.event_id
            WHERE occurrence.event_id = $1
              AND ($2 OR NOT event.hidden_from_public)
              AND occurrence.status <> 'cancelled'
              AND occurrence.starts_at > CURRENT_TIMESTAMP
            ORDER BY occurrence.starts_at
            """,
            event_id,
            include_hidden,
        )
        return [row["id"] for row in rows]

    async def get_application_recipients(self, application_id: int) -> list[int]:
        rows = await self.pool.fetch(
            """
            SELECT application.user_id
            FROM event_applications application
            WHERE application.id = $1
            UNION
            SELECT member.user_id
            FROM event_applications application
            JOIN event_team_members member ON member.team_id = application.team_id
            WHERE application.id = $1
            ORDER BY user_id
            """,
            application_id,
        )
        return [row["user_id"] for row in rows]

    async def get_event_title(self, event_id: int) -> str | None:
        return await self.pool.fetchval(
            "SELECT title FROM events WHERE id = $1", event_id
        )
