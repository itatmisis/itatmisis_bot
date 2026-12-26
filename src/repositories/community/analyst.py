"""Scoped analytical reads. SQL selects only controlled dimensions and counts, never PII."""

from __future__ import annotations

import asyncpg

from community.analyst import (
    AnalystCounts,
    ApplicationCount,
    Bucket,
    FeedbackCount,
    MentorCount,
    MentorshipCount,
    PlanCount,
    PrivacyCount,
    TeamCount,
)


class AnalystReadRepository:
    def __init__(self, pool: asyncpg.Pool) -> None:
        self.pool = pool

    async def _counts(
        self,
        model: type[Bucket],
        query: str,
        *args: object,
    ) -> AnalystCounts[Bucket]:
        rows = await self.pool.fetch(query, *args)
        return AnalystCounts(groups=[model.model_validate(dict(row)) for row in rows])

    async def feedback(self, community_id: int) -> AnalystCounts[FeedbackCount]:
        return await self._counts(
            FeedbackCount,
            """
            SELECT event_id, feedback_type, status, count(*) AS count
            FROM user_feedback WHERE community_id = $1
            GROUP BY event_id, feedback_type, status ORDER BY event_id, feedback_type, status
        """,
            community_id,
        )

    async def mentors(self, community_id: int) -> AnalystCounts[MentorCount]:
        return await self._counts(
            MentorCount,
            """
            SELECT status, availability_status, count(*) AS count
            FROM mentors WHERE community_id = $1
            GROUP BY status, availability_status ORDER BY status, availability_status
        """,
            community_id,
        )

    async def mentorship(
        self,
        community_id: int,
        request_status: str | None,
    ) -> AnalystCounts[MentorshipCount]:
        # As in mentorship notification routing, unmatched requests belong to ITAM.
        return await self._counts(
            MentorshipCount,
            """
            SELECT r.status, count(*) AS count FROM mentorship_requests r
            LEFT JOIN mentors m ON m.id = r.mentor_id
            WHERE coalesce(m.community_id, 1) = $1 AND ($2::text IS NULL OR r.status = $2)
            GROUP BY r.status ORDER BY r.status
        """,
            community_id,
            request_status,
        )

    async def plans(self, event_id: int) -> AnalystCounts[PlanCount]:
        return await self._counts(
            PlanCount,
            """
            SELECT p.occurrence_id, count(*) AS count FROM event_plans p
            JOIN event_occurrences o ON o.id = p.occurrence_id WHERE o.event_id = $1
            GROUP BY p.occurrence_id ORDER BY p.occurrence_id
        """,
            event_id,
        )

    async def applications(self, event_id: int) -> AnalystCounts[ApplicationCount]:
        return await self._counts(
            ApplicationCount,
            """
            SELECT application_type, status, count(*) AS count
            FROM event_applications WHERE event_id = $1
            GROUP BY application_type, status ORDER BY application_type, status
        """,
            event_id,
        )

    async def teams(self, event_id: int) -> AnalystCounts[TeamCount]:
        return await self._counts(
            TeamCount,
            """
            SELECT status, count(*) AS count FROM event_teams WHERE event_id = $1
            GROUP BY status ORDER BY status
        """,
            event_id,
        )

    async def privacy(
        self,
        community_id: int,
        *,
        platform_wide: bool,
    ) -> AnalystCounts[PrivacyCount]:
        # General requests have no community_id. Never guess a tenant when multiple
        # communities exist; only attendance appeals can then be attributed reliably.
        return await self._counts(
            PrivacyCount,
            """
            SELECT p.request_type, p.status, count(*) AS count FROM privacy_requests p
            LEFT JOIN event_occurrences o
              ON p.request_type = 'attendance_appeal' AND o.id = p.subject_id
            LEFT JOIN events e ON e.id = o.event_id
            WHERE $2::boolean OR e.community_id = $1 OR (
                e.id IS NULL AND (SELECT count(*) = 1 AND min(id) = $1 FROM communities)
            )
            GROUP BY p.request_type, p.status
            HAVING count(DISTINCT p.user_id) >= 5
            ORDER BY p.request_type, p.status
        """,
            community_id,
            platform_wide,
        )
