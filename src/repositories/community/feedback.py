from __future__ import annotations

import asyncpg

from community.feedback import EventFeedbackRatings, FeedbackView


class PostgresFeedbackRepository:
    def __init__(self, pool: asyncpg.Pool) -> None:
        self.pool = pool

    async def can_submit_event_feedback(self, *, event_id: int, user_id: int) -> bool:
        return bool(
            await self.pool.fetchval(
                """
                SELECT EXISTS (
                    SELECT 1 FROM events AS event
                    WHERE event.id = $1
                      AND event.feedback_open
                      AND event.status IN ('published', 'archived')
                      AND EXISTS (
                          SELECT 1 FROM event_occurrences AS occurrence
                          WHERE occurrence.event_id = event.id
                            AND occurrence.status <> 'cancelled'
                            AND occurrence.ends_at <= CURRENT_TIMESTAMP
                      )
                ) OR EXISTS (
                    SELECT 1
                    FROM attendance_records AS attendance
                    JOIN event_occurrences AS occurrence
                      ON occurrence.id = attendance.occurrence_id
                    WHERE occurrence.event_id = $1
                      AND attendance.user_id = $2
                      AND attendance.status = 'confirmed'
                      AND (
                          EXISTS (
                              SELECT 1 FROM event_applications AS application
                              WHERE application.event_id = $1
                                AND application.user_id = $2
                                AND application.status IN ('submitted', 'approved', 'waitlisted')
                          )
                          OR EXISTS (
                              SELECT 1 FROM event_plans AS plan
                              WHERE plan.occurrence_id = occurrence.id
                                AND plan.user_id = $2
                          )
                          OR EXISTS (
                              SELECT 1
                              FROM event_applications AS application
                              JOIN event_team_members AS member
                                ON member.team_id = application.team_id
                              WHERE application.event_id = $1
                                AND application.status IN ('submitted', 'approved', 'waitlisted')
                                AND member.user_id = $2
                          )
                      )
                )
                """,
                event_id,
                user_id,
            )
        )

    async def create(
        self,
        *,
        user_id: int,
        feedback_type: str,
        message: str,
        event_id: int | None = None,
        ratings: EventFeedbackRatings | None = None,
        community_id: int = 1,
    ) -> FeedbackView:
        row = await self.pool.fetchrow(
            """
            INSERT INTO user_feedback (
                community_id, user_id, feedback_type, message, event_id, source,
                overall_rating, organization_rating, usefulness_rating, recommendation_rating
            )
            VALUES ($1, $2, $3, $4, $5,
                    CASE WHEN $5::bigint IS NULL THEN 'mini_app_profile' ELSE 'mini_app_event' END,
                    $6, $7, $8, $9)
            RETURNING *, NULL::text AS user_name, NULL::text AS username,
                      NULL::text AS event_title
            """,
            community_id,
            user_id,
            feedback_type,
            message.strip(),
            event_id,
            ratings.overall_rating if ratings else None,
            ratings.organization_rating if ratings else None,
            ratings.usefulness_rating if ratings else None,
            ratings.recommendation_rating if ratings else None,
        )
        assert row is not None
        return FeedbackView(**dict(row))

    async def list_admin(
        self,
        *,
        community_id: int = 1,
        limit: int = 200,
    ) -> list[FeedbackView]:
        rows = await self.pool.fetch(
            """
            SELECT feedback.*,
                   COALESCE(
                       NULLIF(profile.fio, ''),
                       NULLIF(
                           concat_ws(
                               ' ',
                               telegram_user.first_name,
                               telegram_user.last_name
                           ),
                           ''
                       ),
                       telegram_user.username,
                       feedback.user_id::text
                   ) AS user_name,
                   telegram_user.username,
                   event.title AS event_title
            FROM user_feedback AS feedback
            JOIN telegram_users AS telegram_user
              ON telegram_user.id = feedback.user_id
            LEFT JOIN profiles AS profile ON profile.user_id = telegram_user.id
            LEFT JOIN events AS event ON event.id = feedback.event_id
            WHERE feedback.community_id = $1
            ORDER BY
                CASE feedback.status
                    WHEN 'new' THEN 0
                    WHEN 'in_progress' THEN 1
                    ELSE 2
                END,
                feedback.created_at DESC
            LIMIT $2
            """,
            community_id,
            limit,
        )
        return [FeedbackView(**dict(row)) for row in rows]

    async def list_event(
        self,
        *,
        event_id: int,
        limit: int = 500,
    ) -> list[FeedbackView]:
        rows = await self.pool.fetch(
            """
            SELECT feedback.*,
                   COALESCE(NULLIF(profile.fio, ''), telegram_user.username,
                            feedback.user_id::text) AS user_name,
                   telegram_user.username,
                   event.title AS event_title
            FROM user_feedback AS feedback
            JOIN telegram_users AS telegram_user ON telegram_user.id = feedback.user_id
            LEFT JOIN profiles AS profile ON profile.user_id = feedback.user_id
            JOIN events AS event ON event.id = feedback.event_id
            WHERE feedback.event_id = $1
            ORDER BY feedback.created_at DESC
            LIMIT $2
            """,
            event_id,
            limit,
        )
        return [FeedbackView(**dict(row)) for row in rows]

    async def review(
        self,
        *,
        feedback_id: int,
        status: str,
        resolution_note: str,
        actor_id: int,
        community_id: int = 1,
    ) -> FeedbackView | None:
        row = await self.pool.fetchrow(
            """
            UPDATE user_feedback AS feedback
            SET status = $3,
                resolution_note = $4,
                handled_by = $5,
                resolved_at = CASE
                    WHEN $3 IN ('resolved', 'closed') THEN CURRENT_TIMESTAMP
                    ELSE NULL
                END,
                updated_at = CURRENT_TIMESTAMP
            FROM telegram_users AS telegram_user
            LEFT JOIN profiles AS profile ON profile.user_id = telegram_user.id
            WHERE feedback.id = $1
              AND feedback.community_id = $2
              AND telegram_user.id = feedback.user_id
            RETURNING feedback.*,
                      COALESCE(
                          NULLIF(profile.fio, ''),
                          NULLIF(
                              concat_ws(
                                  ' ',
                                  telegram_user.first_name,
                                  telegram_user.last_name
                              ),
                              ''
                          ),
                          telegram_user.username,
                          feedback.user_id::text
                      ) AS user_name,
                      telegram_user.username,
                      (SELECT title FROM events WHERE id = feedback.event_id)
                          AS event_title
            """,
            feedback_id,
            community_id,
            status,
            resolution_note.strip(),
            actor_id,
        )
        return FeedbackView(**dict(row)) if row else None
