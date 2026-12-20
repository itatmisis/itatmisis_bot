from __future__ import annotations

from datetime import datetime
from typing import Literal

import asyncpg

from community.onboarding import (
    OnboardingAdminDashboard,
    OnboardingChallengeUpdate,
    OnboardingParticipant,
    OnboardingProgress,
    OnboardingStand,
    OnboardingTaskId,
    OnboardingTaskProgress,
    PrepareOnboardingStands,
    PreparedOnboardingStands,
)


ParticipantSource = Literal["bot_start", "mini_app", "admin"]


class PostgresOnboardingRepository:
    def __init__(self, pool: asyncpg.Pool) -> None:
        self.pool = pool

    async def ensure_active_participant(
        self,
        *,
        user_id: int,
        source: ParticipantSource,
        community_id: int = 1,
    ) -> int | None:
        row = await self.pool.fetchrow(
            """
            WITH active AS (
                SELECT id
                FROM onboarding_challenges
                WHERE community_id = $2
                  AND status = 'active'
                  AND CURRENT_TIMESTAMP >= starts_at
                  AND CURRENT_TIMESTAMP < ends_at
                ORDER BY starts_at DESC, id DESC
                LIMIT 1
            )
            INSERT INTO onboarding_participants (challenge_id, user_id, source)
            SELECT active.id, $1, $3 FROM active
            ON CONFLICT (challenge_id, user_id) DO UPDATE SET
                source = onboarding_participants.source
            RETURNING challenge_id
            """,
            user_id,
            community_id,
            source,
        )
        return int(row["challenge_id"]) if row else None

    async def active_slug_for_user(
        self,
        *,
        user_id: int,
        community_id: int = 1,
    ) -> str | None:
        challenge_id = await self.ensure_active_participant(
            user_id=user_id,
            source="bot_start",
            community_id=community_id,
        )
        if challenge_id is None:
            return None
        return await self.pool.fetchval(
            "SELECT slug FROM onboarding_challenges WHERE id = $1",
            challenge_id,
        )

    async def record_article_view(
        self,
        *,
        user_id: int,
        article_id: int,
        community_id: int = 1,
    ) -> OnboardingProgress | None:
        challenge_id = await self.ensure_active_participant(
            user_id=user_id,
            source="mini_app",
            community_id=community_id,
        )
        if challenge_id is None:
            return None
        eligible = await self.pool.fetchval(
            """
            SELECT EXISTS (
                SELECT 1
                FROM knowledge_articles AS article
                JOIN knowledge_sections AS section ON section.id = article.section_id
                WHERE article.id = $1
                  AND section.community_id = $2
                  AND article.status = 'published'
                  AND article.catalog_visible
                  AND article.article_type IN ('club', 'course', 'opportunity')
            )
            """,
            article_id,
            community_id,
        )
        if eligible:
            await self.pool.execute(
                """
                INSERT INTO onboarding_article_views (challenge_id, user_id, article_id)
                VALUES ($1, $2, $3)
                ON CONFLICT DO NOTHING
                """,
                challenge_id,
                user_id,
                article_id,
            )
        return await self.get_progress(
            user_id=user_id,
            community_id=community_id,
            auto_enroll=False,
        )

    async def get_progress(
        self,
        *,
        user_id: int,
        community_id: int = 1,
        auto_enroll: bool = True,
    ) -> OnboardingProgress | None:
        if auto_enroll:
            await self.ensure_active_participant(
                user_id=user_id,
                source="mini_app",
                community_id=community_id,
            )
        row = await self.pool.fetchrow(
            """
            SELECT challenge.*, participant.enrolled_at, participant.completed_at,
                   participant.reward_issued_at,
                   CASE WHEN challenge.require_profile_completed THEN
                       CASE WHEN NULLIF(btrim(profile.fio), '') IS NOT NULL
                              AND NULLIF(btrim(profile.educational_group), '') IS NOT NULL
                              AND NULLIF(btrim(profile.bio), '') IS NOT NULL
                              AND cardinality(profile.communication_topics) > 0
                            THEN 1 ELSE 0 END
                       ELSE 1 END AS profile_completed,
                   COALESCE(subscription.total, 0)::integer AS club_subscriptions,
                   COALESCE(article_view.total, 0)::integer AS article_views,
                   COALESCE(plan.total, 0)::integer AS event_plans,
                   COALESCE(stand.total, 0)::integer AS stand_checkins
            FROM onboarding_participants AS participant
            JOIN onboarding_challenges AS challenge ON challenge.id = participant.challenge_id
            LEFT JOIN profiles AS profile ON profile.user_id = participant.user_id
            LEFT JOIN LATERAL (
                SELECT count(DISTINCT subscription.target_id) AS total
                FROM content_subscriptions AS subscription
                JOIN clubs AS club
                  ON club.id = subscription.target_id
                 AND club.community_id = challenge.community_id
                 AND club.unit_type = 'club'
                WHERE subscription.user_id = participant.user_id
                  AND subscription.target_type = 'club'
                  AND subscription.notifications_enabled
            ) AS subscription ON TRUE
            LEFT JOIN LATERAL (
                SELECT count(*) AS total
                FROM onboarding_article_views AS view
                WHERE view.challenge_id = challenge.id
                  AND view.user_id = participant.user_id
            ) AS article_view ON TRUE
            LEFT JOIN LATERAL (
                SELECT count(*) AS total
                FROM event_plans AS event_plan
                WHERE event_plan.user_id = participant.user_id
                  AND event_plan.created_at >= GREATEST(challenge.starts_at, participant.enrolled_at)
                  AND event_plan.created_at < challenge.ends_at
            ) AS plan ON TRUE
            LEFT JOIN LATERAL (
                SELECT count(DISTINCT mapping.club_id) AS total
                FROM onboarding_challenge_stands AS mapping
                JOIN event_occurrences AS occurrence ON occurrence.event_id = mapping.event_id
                JOIN attendance_records AS attendance
                  ON attendance.occurrence_id = occurrence.id
                 AND attendance.user_id = participant.user_id
                 AND attendance.status = 'confirmed'
                 AND attendance.checked_in_at >= GREATEST(challenge.starts_at, participant.enrolled_at)
                 AND attendance.checked_in_at < challenge.ends_at
                WHERE mapping.challenge_id = challenge.id
            ) AS stand ON TRUE
            WHERE participant.user_id = $1
              AND challenge.community_id = $2
              AND challenge.status = 'active'
              AND CURRENT_TIMESTAMP >= challenge.starts_at
              AND CURRENT_TIMESTAMP < challenge.ends_at
            ORDER BY
                participant.enrolled_at DESC
            LIMIT 1
            """,
            user_id,
            community_id,
        )
        if row is None:
            return None
        progress = self._progress_from_row(row, stands=await self.list_stands(
            challenge_id=row["id"], user_id=user_id
        ))
        if progress.completed and row["completed_at"] is None:
            completed_at = await self.pool.fetchval(
                """
                UPDATE onboarding_participants
                SET completed_at = CURRENT_TIMESTAMP
                WHERE challenge_id = $1 AND user_id = $2 AND completed_at IS NULL
                RETURNING completed_at
                """,
                row["id"],
                user_id,
            )
            progress = progress.model_copy(update={"completed_at": completed_at})
        return progress

    @staticmethod
    def _progress_from_row(
        row: asyncpg.Record,
        *,
        stands: list[OnboardingStand],
    ) -> OnboardingProgress:
        required_stands = int(row["required_stand_checkins"])
        stand_title = (
            f"Познакомься с {required_stands} клубами"
            if required_stands != 1
            else "Познакомься с клубом"
        )
        specifications: list[tuple[OnboardingTaskId, str, int, int]] = [
            (
                "profile",
                "Заполни профиль",
                int(row["profile_completed"]),
                1 if row["require_profile_completed"] else 0,
            ),
            (
                "club_subscription",
                "Подпишись на новости клуба",
                int(row["club_subscriptions"]),
                int(row["required_club_subscriptions"]),
            ),
            (
                "article_views",
                "Открой две карточки в витрине",
                int(row["article_views"]),
                int(row["required_article_views"]),
            ),
            (
                "event_plans",
                "Добавь событие в планы",
                int(row["event_plans"]),
                int(row["required_event_plans"]),
            ),
            (
                "stand_checkins",
                stand_title,
                int(row["stand_checkins"]),
                required_stands,
            ),
        ]
        tasks = [
            OnboardingTaskProgress(
                id=task_id,
                title=title,
                current=min(current, required) if required else 0,
                required=required,
                completed=current >= required,
            )
            for task_id, title, current, required in specifications
            if required > 0
        ]
        completed_tasks = sum(task.completed for task in tasks)
        return OnboardingProgress(
            challenge_id=row["id"],
            slug=row["slug"],
            title=row["title"],
            description=row["description"],
            reward_title=row["reward_title"],
            starts_at=row["starts_at"],
            ends_at=row["ends_at"],
            status=row["status"],
            enrolled_at=row["enrolled_at"],
            completed_at=row["completed_at"],
            reward_issued_at=row["reward_issued_at"],
            tasks=tasks,
            stands=stands,
            completed_tasks=completed_tasks,
            total_tasks=len(tasks),
            completed=completed_tasks == len(tasks),
        )

    async def list_stands(
        self,
        *,
        challenge_id: int,
        user_id: int | None = None,
    ) -> list[OnboardingStand]:
        rows = await self.pool.fetch(
            """
            SELECT club.id AS club_id, club.title AS club_title,
                   club.logo_url AS club_logo_url,
                   event.id AS event_id, event.title AS event_title,
                   event.status AS event_status,
                   occurrence.id AS occurrence_id,
                   attendance.checked_in_at
            FROM onboarding_challenge_stands AS mapping
            JOIN clubs AS club ON club.id = mapping.club_id
            JOIN events AS event ON event.id = mapping.event_id
            LEFT JOIN LATERAL (
                SELECT item.id
                FROM event_occurrences AS item
                WHERE item.event_id = event.id
                ORDER BY item.starts_at, item.id
                LIMIT 1
            ) AS occurrence ON TRUE
            LEFT JOIN attendance_records AS attendance
              ON attendance.occurrence_id = occurrence.id
             AND attendance.user_id = $2
             AND attendance.status = 'confirmed'
            WHERE mapping.challenge_id = $1
            ORDER BY club.title
            """,
            challenge_id,
            user_id,
        )
        return [OnboardingStand(**dict(row)) for row in rows]

    async def admin_dashboard(
        self,
        *,
        community_id: int = 1,
    ) -> OnboardingAdminDashboard | None:
        challenge = await self.pool.fetchrow(
            """
            SELECT challenge.*,
                   count(participant.user_id)::integer AS enrolled_count,
                   count(*) FILTER (WHERE participant.completed_at IS NOT NULL)::integer AS completed_count,
                   count(*) FILTER (WHERE participant.completed_at IS NOT NULL AND participant.reward_issued_at IS NULL)::integer AS awaiting_reward_count,
                   count(*) FILTER (WHERE participant.reward_issued_at IS NOT NULL)::integer AS reward_issued_count
            FROM onboarding_challenges AS challenge
            LEFT JOIN onboarding_participants AS participant ON participant.challenge_id = challenge.id
            WHERE challenge.community_id = $1
            GROUP BY challenge.id
            ORDER BY (challenge.status = 'active') DESC, challenge.starts_at DESC, challenge.id DESC
            LIMIT 1
            """,
            community_id,
        )
        if challenge is None:
            return None
        participant_rows = await self.pool.fetch(
            """
            SELECT participant.user_id,
                   COALESCE(NULLIF(btrim(profile.fio), ''),
                            NULLIF(btrim(concat_ws(' ', account.first_name, account.last_name)), ''),
                            account.username, account.id::text) AS display_name,
                   account.username, profile.educational_group,
                   participant.enrolled_at, participant.completed_at,
                   participant.reward_issued_at,
                   CASE WHEN challenge.require_profile_completed THEN
                       CASE WHEN NULLIF(btrim(profile.fio), '') IS NOT NULL
                              AND NULLIF(btrim(profile.educational_group), '') IS NOT NULL
                              AND NULLIF(btrim(profile.bio), '') IS NOT NULL
                              AND cardinality(profile.communication_topics) > 0
                            THEN TRUE ELSE FALSE END
                       ELSE TRUE END AS profile_completed,
                   COALESCE(subscription.total, 0)::integer AS club_subscriptions,
                   COALESCE(article_view.total, 0)::integer AS article_views,
                   COALESCE(plan.total, 0)::integer AS event_plans,
                   COALESCE(stand.total, 0)::integer AS stand_checkins
            FROM onboarding_participants AS participant
            JOIN onboarding_challenges AS challenge ON challenge.id = participant.challenge_id
            JOIN telegram_users AS account ON account.id = participant.user_id
            LEFT JOIN profiles AS profile ON profile.user_id = participant.user_id
            LEFT JOIN LATERAL (
                SELECT count(DISTINCT subscription.target_id) AS total
                FROM content_subscriptions AS subscription
                JOIN clubs AS club
                  ON club.id = subscription.target_id
                 AND club.community_id = challenge.community_id
                 AND club.unit_type = 'club'
                WHERE subscription.user_id = participant.user_id
                  AND subscription.target_type = 'club'
                  AND subscription.notifications_enabled
            ) AS subscription ON TRUE
            LEFT JOIN LATERAL (
                SELECT count(*) AS total
                FROM onboarding_article_views AS view
                WHERE view.challenge_id = challenge.id
                  AND view.user_id = participant.user_id
            ) AS article_view ON TRUE
            LEFT JOIN LATERAL (
                SELECT count(*) AS total
                FROM event_plans AS event_plan
                WHERE event_plan.user_id = participant.user_id
                  AND event_plan.created_at >= GREATEST(challenge.starts_at, participant.enrolled_at)
                  AND event_plan.created_at < challenge.ends_at
            ) AS plan ON TRUE
            LEFT JOIN LATERAL (
                SELECT count(DISTINCT mapping.club_id) AS total
                FROM onboarding_challenge_stands AS mapping
                JOIN event_occurrences AS occurrence ON occurrence.event_id = mapping.event_id
                JOIN attendance_records AS attendance
                  ON attendance.occurrence_id = occurrence.id
                 AND attendance.user_id = participant.user_id
                 AND attendance.status = 'confirmed'
                 AND attendance.checked_in_at >= GREATEST(challenge.starts_at, participant.enrolled_at)
                 AND attendance.checked_in_at < challenge.ends_at
                WHERE mapping.challenge_id = challenge.id
            ) AS stand ON TRUE
            WHERE participant.challenge_id = $1
            ORDER BY participant.completed_at DESC NULLS LAST, participant.enrolled_at DESC
            """,
            challenge["id"],
        )
        participants: list[OnboardingParticipant] = []
        for row in participant_rows:
            required = [
                bool(row["profile_completed"]) if challenge["require_profile_completed"] else True,
                row["club_subscriptions"] >= challenge["required_club_subscriptions"],
                row["article_views"] >= challenge["required_article_views"],
                row["event_plans"] >= challenge["required_event_plans"],
                row["stand_checkins"] >= challenge["required_stand_checkins"],
            ]
            enabled = [
                challenge["require_profile_completed"],
                challenge["required_club_subscriptions"] > 0,
                challenge["required_article_views"] > 0,
                challenge["required_event_plans"] > 0,
                challenge["required_stand_checkins"] > 0,
            ]
            participants.append(OnboardingParticipant(
                **dict(row),
                completed_tasks=sum(done for done, include in zip(required, enabled) if include),
                total_tasks=sum(enabled),
            ))
        return OnboardingAdminDashboard(
            challenge_id=challenge["id"],
            campaign_id=challenge["campaign_id"],
            slug=challenge["slug"],
            title=challenge["title"],
            description=challenge["description"],
            reward_title=challenge["reward_title"],
            starts_at=challenge["starts_at"],
            ends_at=challenge["ends_at"],
            status=challenge["status"],
            require_profile_completed=challenge["require_profile_completed"],
            required_club_subscriptions=challenge["required_club_subscriptions"],
            required_article_views=challenge["required_article_views"],
            required_event_plans=challenge["required_event_plans"],
            required_stand_checkins=challenge["required_stand_checkins"],
            enrolled_count=challenge["enrolled_count"],
            completed_count=challenge["completed_count"],
            awaiting_reward_count=challenge["awaiting_reward_count"],
            reward_issued_count=challenge["reward_issued_count"],
            participants=participants,
            stands=await self.list_stands(challenge_id=challenge["id"]),
        )

    async def update_challenge(
        self,
        *,
        challenge_id: int,
        payload: OnboardingChallengeUpdate,
    ) -> bool:
        values = payload.model_dump(exclude_unset=True)
        if not values:
            return False
        current = await self.pool.fetchrow(
            "SELECT starts_at, ends_at FROM onboarding_challenges WHERE id = $1",
            challenge_id,
        )
        if current is None:
            return False
        starts_at = values.get("starts_at", current["starts_at"])
        ends_at = values.get("ends_at", current["ends_at"])
        if ends_at <= starts_at:
            raise ValueError("ends_at must be later than starts_at")
        parameters: list[object] = [challenge_id]
        assignments: list[str] = []
        for field, value in values.items():
            parameters.append(value)
            assignments.append(f"{field} = ${len(parameters)}")
        assignments.append("updated_at = CURRENT_TIMESTAMP")
        result = await self.pool.execute(
            f"UPDATE onboarding_challenges SET {', '.join(assignments)} WHERE id = $1",  # noqa: S608
            *parameters,
        )
        return result == "UPDATE 1"

    async def set_reward_issued(
        self,
        *,
        challenge_id: int,
        user_id: int,
        actor_id: int | None,
        issued: bool,
    ) -> bool:
        if issued:
            result = await self.pool.execute(
                """
                UPDATE onboarding_participants
                SET reward_issued_at = CURRENT_TIMESTAMP, reward_issued_by = $3
                WHERE challenge_id = $1 AND user_id = $2
                  AND completed_at IS NOT NULL
                """,
                challenge_id,
                user_id,
                actor_id,
            )
        else:
            result = await self.pool.execute(
                """
                UPDATE onboarding_participants
                SET reward_issued_at = NULL, reward_issued_by = NULL
                WHERE challenge_id = $1 AND user_id = $2
                  AND reward_issued_at IS NOT NULL
                """,
                challenge_id,
                user_id,
            )
        return result == "UPDATE 1"

    async def prepare_stands(
        self,
        *,
        challenge_id: int,
        payload: PrepareOnboardingStands,
        actor_id: int,
    ) -> PreparedOnboardingStands:
        created_event_ids: list[int] = []
        existing_event_ids: list[int] = []
        async with self.pool.acquire() as connection:
            async with connection.transaction():
                challenge = await connection.fetchrow(
                    """
                    SELECT id, community_id, campaign_id, slug
                    FROM onboarding_challenges
                    WHERE id = $1
                    FOR UPDATE
                    """,
                    challenge_id,
                )
                if challenge is None:
                    raise ValueError("challenge not found")
                if challenge["campaign_id"] is None:
                    raise ValueError("challenge campaign is not configured")
                activity_type_id = await connection.fetchval(
                    """
                    SELECT id FROM activity_types
                    WHERE community_id = $1 AND slug = 'event' AND status = 'active'
                    LIMIT 1
                    """,
                    challenge["community_id"],
                )
                semester_id = await connection.fetchval(
                    """
                    SELECT id FROM semesters
                    WHERE community_id = $1 AND status = 'active'
                    ORDER BY starts_on DESC, id DESC LIMIT 1
                    """,
                    challenge["community_id"],
                )
                if activity_type_id is None:
                    raise ValueError("event activity type is not configured")
                clubs = await connection.fetch(
                    """
                    SELECT id, slug, title
                    FROM clubs
                    WHERE community_id = $1
                      AND unit_type = 'club'
                      AND lifecycle_status = 'active'
                    ORDER BY title
                    """,
                    challenge["community_id"],
                )
                for club in clubs:
                    event_slug = f"{challenge['slug']}-{club['slug'].replace('_', '-')}-stand"
                    event_id = await connection.fetchval(
                        "SELECT id FROM events WHERE community_id = $1 AND slug = $2",
                        challenge["community_id"],
                        event_slug,
                    )
                    if event_id is None:
                        event_id = await connection.fetchval(
                            """
                            INSERT INTO events (
                                community_id, campaign_id, slug, title, summary,
                                description, event_type, participation_policy,
                                base_points, bonus_points_limit, status, created_by,
                                activity_origin, activity_type_id, semester_id
                            ) VALUES (
                                $1, $2, $3, $4, $5, $6, 'club_stand', 'open',
                                0, 0, 'draft', $7, 'own', $8, $9
                            )
                            RETURNING id
                            """,
                            challenge["community_id"],
                            challenge["campaign_id"],
                            event_slug,
                            f"Стойка: {club['title']}",
                            "Познакомьтесь с клубом и отметьтесь после разговора.",
                            "Поговорите с представителем клуба, задайте вопросы и отсканируйте динамический QR‑код на стойке.",
                            actor_id,
                            activity_type_id,
                            semester_id,
                        )
                        created_event_ids.append(int(event_id))
                    else:
                        existing_event_ids.append(int(event_id))
                    occurrence_id = await connection.fetchval(
                        "SELECT id FROM event_occurrences WHERE event_id = $1 ORDER BY id LIMIT 1",
                        event_id,
                    )
                    if occurrence_id is None:
                        await connection.execute(
                            """
                            INSERT INTO event_occurrences (
                                event_id, starts_at, ends_at, place_name, place_details
                            ) VALUES ($1, $2, $3, $4, $5)
                            """,
                            event_id,
                            payload.starts_at,
                            payload.ends_at,
                            payload.place_name,
                            payload.place_details,
                        )
                    await connection.execute(
                        """
                        INSERT INTO activity_clubs (entity_type, entity_id, club_id, relationship)
                        VALUES ('event', $1, $2, 'lead')
                        ON CONFLICT (entity_type, entity_id, club_id) DO UPDATE
                        SET relationship = 'lead'
                        """,
                        event_id,
                        club["id"],
                    )
                    await connection.execute(
                        """
                        INSERT INTO onboarding_challenge_stands (challenge_id, event_id, club_id)
                        VALUES ($1, $2, $3)
                        ON CONFLICT (challenge_id, club_id) DO UPDATE
                        SET event_id = EXCLUDED.event_id
                        """,
                        challenge_id,
                        event_id,
                        club["id"],
                    )
        return PreparedOnboardingStands(
            created_event_ids=created_event_ids,
            existing_event_ids=existing_event_ids,
            stands=await self.list_stands(challenge_id=challenge_id),
        )
