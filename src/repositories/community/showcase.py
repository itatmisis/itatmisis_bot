from __future__ import annotations

import json

import asyncpg

from community.showcase import (
    AdminMentorshipRequest,
    AdminMentor,
    AdminMentorSummary,
    Mentor,
    MentorCreate,
    MentorLink,
    MentorSummary,
    MentorUpdate,
    MentorshipRequest,
    MentorshipRequestCreate,
    MentorshipNotification,
    MentorshipProgramSettings,
    MentorshipProgramSettingsUpdate,
    MentorshipRequestUpdate,
)
from community.attendance import UserLookup


MENTOR_SUMMARY_COLUMNS = """
    mentor.id, mentor.community_id, mentor.slug, mentor.display_name,
    mentor.headline, mentor.specialties, mentor.formats,
    mentor.availability_status, mentor.status, mentor.photo_url,
    mentor.source_url, mentor.sort_order
"""

MENTOR_BINDING_COLUMNS = """
    mentor.telegram_user_id,
    COALESCE(NULLIF(profile.fio, ''),
        NULLIF(TRIM(CONCAT_WS(' ', telegram.first_name, telegram.last_name)), ''),
        telegram.username, telegram.id::text) AS telegram_user_name,
    telegram.username AS telegram_username
"""

MENTORSHIP_ACTIVE_STATUSES = ("submitted", "matching", "contacted", "accepted")

MENTORSHIP_REQUEST_SELECT = """
    SELECT request.id, request.mentor_id, mentor.display_name AS mentor_name,
           mentor.telegram_user_id AS mentor_telegram_user_id,
           mentor_telegram.username AS mentor_telegram_username,
           request.user_id,
           COALESCE(NULLIF(btrim(profile.public_name), ''), NULLIF(TRIM(CONCAT_WS(' ', telegram.first_name, telegram.last_name)), ''), telegram.username, telegram.id::text) AS user_name,
           telegram.username AS user_username,
           request.goal, request.context, request.preferred_format,
           request.status, request.admin_note, request.handled_by,
           request.created_at, request.updated_at,
           request.manager_comment,
           COALESCE(stages.stage_history, '[]'::jsonb) AS stage_history,
           COALESCE(stages.stage_history_complete, FALSE)
               AS stage_history_complete
    FROM mentorship_requests AS request
    JOIN telegram_users AS telegram ON telegram.id = request.user_id
    LEFT JOIN profiles AS profile ON profile.user_id = request.user_id
    LEFT JOIN mentors AS mentor ON mentor.id = request.mentor_id
    LEFT JOIN telegram_users AS mentor_telegram
      ON mentor_telegram.id = mentor.telegram_user_id
    LEFT JOIN LATERAL (
        SELECT jsonb_agg(jsonb_build_object(
                   'id', history.id,
                   'from_status', history.from_status,
                   'to_status', history.to_status,
                   'entered_at', history.entered_at,
                   'exited_at', history.exited_at
               ) ORDER BY history.entered_at, history.id) AS stage_history,
               bool_or(history.from_status IS NULL)
                   AS stage_history_complete
        FROM (
            SELECT stage.*,
                   LEAD(stage.entered_at) OVER (
                       ORDER BY stage.entered_at, stage.id
                   ) AS exited_at
            FROM mentorship_request_stage_history AS stage
            WHERE stage.request_id = request.id
        ) AS history
    ) AS stages ON TRUE
"""


def mentorship_request_limit_message(status: str) -> str:
    if status in MENTORSHIP_ACTIVE_STATUSES:
        return (
            "Сейчас у тебя уже есть активная заявка. Лучше сосредоточиться на одном "
            "диалоге: так проще применить обратную связь и понять, что действительно "
            "помогает. Если хочешь выбрать другого ментора, отзови текущую заявку"
        )
    return (
        "Новую заявку можно отправить через 7 дней после предыдущей. Небольшая пауза "
        "поможет спокойно осмыслить рекомендации и точнее сформулировать следующий запрос"
    )


class PostgresShowcaseRepository:
    def __init__(self, pool: asyncpg.Pool) -> None:
        self.pool = pool

    async def list_mentors(
        self,
        *,
        community_id: int,
        query: str | None = None,
        specialty: str | None = None,
        include_unpublished: bool = False,
    ) -> list[MentorSummary]:
        rows = await self.pool.fetch(
            f"""
            SELECT {MENTOR_SUMMARY_COLUMNS}
            FROM mentors AS mentor
            WHERE mentor.community_id = $1
              AND ($2::boolean OR mentor.status = 'published')
              AND (
                $3::text IS NULL
                OR mentor.display_name ILIKE '%' || $3 || '%'
                OR mentor.headline ILIKE '%' || $3 || '%'
                OR EXISTS (
                    SELECT 1 FROM unnest(mentor.specialties) AS tag
                    WHERE tag ILIKE '%' || $3 || '%'
                )
              )
              AND (
                $4::text IS NULL
                OR EXISTS (
                    SELECT 1 FROM unnest(mentor.specialties) AS tag
                    WHERE lower(tag) = lower($4)
                )
              )
            ORDER BY mentor.sort_order, mentor.display_name, mentor.id
            """,
            community_id,
            include_unpublished,
            query or None,
            specialty or None,
        )
        return [MentorSummary(**dict(row)) for row in rows]

    async def get_mentor(
        self,
        *,
        mentor_id: int | None = None,
        slug: str | None = None,
        include_unpublished: bool = False,
    ) -> Mentor | None:
        row = await self.pool.fetchrow(
            f"""
            SELECT {MENTOR_SUMMARY_COLUMNS}, mentor.bio, mentor.work_experience,
                   mentor.help_topics, mentor.audiences, mentor.links
            FROM mentors AS mentor
            WHERE ($1::bigint IS NULL OR mentor.id = $1)
              AND ($2::text IS NULL OR mentor.slug = $2)
              AND ($3::boolean OR mentor.status = 'published')
            ORDER BY mentor.id
            LIMIT 1
            """,
            mentor_id,
            slug,
            include_unpublished,
        )
        if row is None:
            return None
        data = dict(row)
        raw_links = data.get("links") or []
        if isinstance(raw_links, str):
            raw_links = json.loads(raw_links)
        data["links"] = [MentorLink(**link) for link in raw_links]
        return Mentor(**data)

    async def list_admin_mentors(
        self, *, community_id: int
    ) -> list[AdminMentorSummary]:
        rows = await self.pool.fetch(
            f"""
            SELECT {MENTOR_SUMMARY_COLUMNS}, {MENTOR_BINDING_COLUMNS}
            FROM mentors AS mentor
            LEFT JOIN telegram_users AS telegram
                ON telegram.id = mentor.telegram_user_id
            LEFT JOIN profiles AS profile ON profile.user_id = telegram.id
            WHERE mentor.community_id = $1
            ORDER BY mentor.sort_order, mentor.display_name, mentor.id
            """,
            community_id,
        )
        return [AdminMentorSummary(**dict(row)) for row in rows]

    async def export_mentors(self, *, community_id: int) -> list[dict[str, object]]:
        rows = await self.pool.fetch(
            """
            WITH card_positions AS (
                SELECT id, row_number() OVER (
                    ORDER BY sort_order, display_name, id
                ) AS card_position
                FROM mentors
                WHERE community_id = $1 AND status = 'published'
            )
            SELECT mentor.*, positions.card_position,
                   telegram.username AS telegram_username,
                   COALESCE(NULLIF(profile.fio, ''),
                       NULLIF(TRIM(CONCAT_WS(' ', telegram.first_name, telegram.last_name)), ''),
                       telegram.username) AS telegram_user_name
            FROM mentors AS mentor
            LEFT JOIN card_positions AS positions ON positions.id = mentor.id
            LEFT JOIN telegram_users AS telegram ON telegram.id = mentor.telegram_user_id
            LEFT JOIN profiles AS profile ON profile.user_id = telegram.id
            WHERE mentor.community_id = $1
            ORDER BY mentor.sort_order, mentor.display_name, mentor.id
            """,
            community_id,
        )
        return [dict(row) for row in rows]

    async def get_admin_mentor(self, *, mentor_id: int) -> AdminMentor | None:
        row = await self.pool.fetchrow(
            f"""
            SELECT {MENTOR_SUMMARY_COLUMNS}, mentor.bio, mentor.work_experience,
                   mentor.help_topics, mentor.audiences, mentor.links,
                   {MENTOR_BINDING_COLUMNS}
            FROM mentors AS mentor
            LEFT JOIN telegram_users AS telegram
                ON telegram.id = mentor.telegram_user_id
            LEFT JOIN profiles AS profile ON profile.user_id = telegram.id
            WHERE mentor.id = $1
            """,
            mentor_id,
        )
        if row is None:
            return None
        data = dict(row)
        raw_links = data.get("links") or []
        if isinstance(raw_links, str):
            raw_links = json.loads(raw_links)
        data["links"] = [MentorLink(**link) for link in raw_links]
        return AdminMentor(**data)

    async def list_admin_mentors_for_export(
        self, *, community_id: int
    ) -> list[AdminMentor]:
        rows = await self.pool.fetch(
            f"""
            SELECT {MENTOR_SUMMARY_COLUMNS}, mentor.bio, mentor.work_experience,
                   mentor.help_topics, mentor.audiences, mentor.links,
                   {MENTOR_BINDING_COLUMNS}
            FROM mentors AS mentor
            LEFT JOIN telegram_users AS telegram
                ON telegram.id = mentor.telegram_user_id
            LEFT JOIN profiles AS profile ON profile.user_id = telegram.id
            WHERE mentor.community_id = $1
            ORDER BY mentor.sort_order, mentor.display_name, mentor.id
            """,
            community_id,
        )
        mentors = []
        for row in rows:
            data = dict(row)
            raw_links = data.get("links") or []
            if isinstance(raw_links, str):
                raw_links = json.loads(raw_links)
            data["links"] = [MentorLink(**link) for link in raw_links]
            mentors.append(AdminMentor(**data))
        return mentors


    async def search_users(self, query: str, limit: int = 20) -> list[UserLookup]:
        normalized = query.strip().lstrip("@").lower()
        if not normalized:
            return []
        rows = await self.pool.fetch(
            """
            SELECT telegram.id,
                   COALESCE(NULLIF(btrim(profile.public_name), ''),
                       NULLIF(TRIM(CONCAT_WS(' ', telegram.first_name, telegram.last_name)), ''),
                       telegram.username, telegram.id::text) AS display_name,
                   telegram.username, profile.educational_group
            FROM telegram_users AS telegram
            LEFT JOIN profiles AS profile ON profile.user_id = telegram.id
            WHERE telegram.id::text = $1
               OR COALESCE(telegram.username, '') ILIKE '%' || $1 || '%'
               OR COALESCE(telegram.first_name, '') ILIKE '%' || $1 || '%'
               OR COALESCE(telegram.last_name, '') ILIKE '%' || $1 || '%'
               OR COALESCE(profile.fio, '') ILIKE '%' || $1 || '%'
               OR COALESCE(profile.educational_group, '') ILIKE '%' || $1 || '%'
            ORDER BY CASE WHEN telegram.id::text = $1 THEN 0 ELSE 1 END,
                     display_name
            LIMIT $2
            """,
            normalized,
            limit,
        )
        return [UserLookup(**dict(row)) for row in rows]

    async def create_mentor(self, payload: MentorCreate, *, actor_id: int) -> int:
        if payload.telegram_user_id is not None and not await self.pool.fetchval(
            "SELECT EXISTS(SELECT 1 FROM telegram_users WHERE id = $1)",
            payload.telegram_user_id,
        ):
            raise ValueError("Telegram user not found in the bot database")
        try:
            return int(
                await self.pool.fetchval(
                    """
                    INSERT INTO mentors (
                        community_id, slug, display_name, headline, bio,
                        work_experience, help_topics, audiences, specialties,
                        formats, links, availability_status, status, photo_url,
                        source_url, sort_order, created_by, updated_by, published_at,
                        telegram_user_id
                    )
                    VALUES (
                        $1, $2, $3, $4, $5, $6, $7, $8, $9, $10,
                        $11::jsonb, $12, $13, $14, $15, $16, $17, $17,
                        CASE WHEN $13 = 'published' THEN CURRENT_TIMESTAMP END,
                        $18
                    )
                    RETURNING id
                    """,
                    payload.community_id,
                    payload.slug,
                    payload.display_name,
                    payload.headline,
                    payload.bio,
                    payload.work_experience,
                    payload.help_topics,
                    payload.audiences,
                    payload.specialties,
                    payload.formats,
                    json.dumps([link.model_dump() for link in payload.links]),
                    payload.availability_status,
                    payload.status,
                    payload.photo_url,
                    payload.source_url,
                    payload.sort_order,
                    actor_id,
                    payload.telegram_user_id,
                )
            )
        except asyncpg.UniqueViolationError as error:
            if error.constraint_name == "mentors_telegram_user_unique_idx":
                raise ValueError(
                    "This Telegram user is already bound to another mentor"
                ) from error
            raise ValueError("A mentor with this address already exists") from error

    async def update_mentor(
        self, mentor_id: int, payload: MentorUpdate, *, actor_id: int
    ) -> bool:
        if (
            "telegram_user_id" in payload.model_fields_set
            and payload.telegram_user_id is not None
            and not await self.pool.fetchval(
                "SELECT EXISTS(SELECT 1 FROM telegram_users WHERE id = $1)",
                payload.telegram_user_id,
            )
        ):
            raise ValueError("Telegram user not found in the bot database")
        assignments: list[str] = []
        values: list[object] = [mentor_id]
        for field in payload.model_fields_set:
            value = getattr(payload, field)
            values.append(
                json.dumps([link.model_dump() for link in value])
                if field == "links" and value is not None
                else value
            )
            cast = "::jsonb" if field == "links" else ""
            assignments.append(f"{field} = ${len(values)}{cast}")
        values.append(actor_id)
        assignments.extend(
            [
                f"updated_by = ${len(values)}",
                "updated_at = CURRENT_TIMESTAMP",
            ]
        )
        if "status" in payload.model_fields_set and payload.status == "published":
            assignments.append("published_at = COALESCE(published_at, CURRENT_TIMESTAMP)")
        try:
            result = await self.pool.execute(
                f"UPDATE mentors SET {', '.join(assignments)} WHERE id = $1",  # noqa: S608
                *values,
            )
        except asyncpg.UniqueViolationError as error:
            if error.constraint_name == "mentors_telegram_user_unique_idx":
                raise ValueError(
                    "This Telegram user is already bound to another mentor"
                ) from error
            raise
        return result == "UPDATE 1"

    async def submit_request(
        self,
        payload: MentorshipRequestCreate,
        *,
        user_id: int,
        track_analytics: bool = False,
    ) -> MentorshipRequest:
        async with self.pool.acquire() as connection:
            async with connection.transaction():
                # Serialize submissions per user so concurrent requests to different
                # mentors cannot bypass the one-at-a-time rule.
                await connection.execute("SELECT pg_advisory_xact_lock($1)", user_id)
                blocking_request = await connection.fetchrow(
                    """
                    SELECT id, status, created_at
                    FROM mentorship_requests
                    WHERE user_id = $1
                      AND status <> 'withdrawn'
                      AND (
                          status IN ('submitted', 'matching', 'contacted', 'accepted')
                          OR created_at > CURRENT_TIMESTAMP - INTERVAL '7 days'
                      )
                    ORDER BY
                        CASE WHEN status IN (
                            'submitted', 'matching', 'contacted', 'accepted'
                        ) THEN 0 ELSE 1 END,
                        created_at DESC,
                        id DESC
                    LIMIT 1
                    """,
                    user_id,
                )
                if blocking_request is not None:
                    raise ValueError(
                        mentorship_request_limit_message(blocking_request["status"])
                    )
                if payload.mentor_id is not None:
                    available = await connection.fetchval(
                        """
                        SELECT EXISTS(
                            SELECT 1 FROM mentors
                            WHERE id = $1 AND status = 'published'
                              AND availability_status <> 'closed'
                        )
                        """,
                        payload.mentor_id,
                    )
                    if not available:
                        raise ValueError("mentor is not accepting requests")
                request_id = await connection.fetchval(
                    """
                    INSERT INTO mentorship_requests (
                        mentor_id, user_id, goal, context, preferred_format
                    ) VALUES ($1, $2, $3, $4, $5)
                    ON CONFLICT DO NOTHING
                    RETURNING id
                    """,
                    payload.mentor_id,
                    user_id,
                    payload.goal,
                    payload.context,
                    payload.preferred_format,
                )
                if request_id is None:
                    request_id = await connection.fetchval(
                        """
                        SELECT id FROM mentorship_requests
                        WHERE user_id = $1
                          AND mentor_id IS NOT DISTINCT FROM $2
                          AND status IN ('submitted', 'matching', 'contacted', 'accepted')
                        ORDER BY created_at DESC LIMIT 1
                        """,
                        user_id,
                        payload.mentor_id,
                    )
                else:
                    await self._enqueue_mentorship_notifications(
                        connection,
                        request_id=int(request_id),
                    )
                    if track_analytics:
                        mentor_slug = (
                            await connection.fetchval(
                                "SELECT slug FROM mentors WHERE id = $1",
                                payload.mentor_id,
                            )
                            if payload.mentor_id is not None
                            else None
                        )
                        properties: dict[str, object] = {
                            "result": "success",
                            "target_type": "mentor" if payload.mentor_id else "matching",
                            "matching": payload.mentor_id is None,
                            "request_id": int(request_id),
                        }
                        if mentor_slug:
                            properties["mentor_slug"] = mentor_slug
                        if payload.visit_id:
                            properties["visit_id"] = payload.visit_id
                        await connection.execute(
                            """
                            INSERT INTO analytics_events (
                                event_name, user_id, community_id, surface,
                                entity_type, entity_id, properties
                            ) VALUES (
                                'mentorship_requested', $1, 1, 'mini_app',
                                'mentor', $2, $3::jsonb
                            )
                            """,
                            user_id,
                            str(payload.mentor_id) if payload.mentor_id else None,
                            json.dumps(properties, ensure_ascii=False),
                        )
        item = await self.get_request(int(request_id))
        if item is not None:
            return MentorshipRequest.model_validate(item.model_dump())
        raise RuntimeError("created mentorship request could not be loaded")

    @staticmethod
    async def _enqueue_mentorship_notifications(
        connection: asyncpg.Connection | asyncpg.pool.PoolConnectionProxy,
        *,
        request_id: int,
    ) -> None:
        await connection.execute(
            """
            UPDATE mentorship_notification_outbox AS notification
            SET status = 'cancelled', updated_at = CURRENT_TIMESTAMP
            FROM mentorship_requests AS request
            LEFT JOIN mentors AS mentor ON mentor.id = request.mentor_id
            WHERE notification.request_id = request.id
              AND request.id = $1
              AND notification.recipient_kind = 'mentor'
              AND notification.status IN ('pending', 'processing', 'failed')
              AND notification.recipient_chat_id IS DISTINCT FROM mentor.telegram_user_id
            """,
            request_id,
        )
        await connection.execute(
            """
            INSERT INTO mentorship_notification_outbox (
                request_id, recipient_kind, recipient_chat_id
            )
            SELECT request.id, 'mentor', mentor.telegram_user_id
            FROM mentorship_requests AS request
            JOIN mentors AS mentor ON mentor.id = request.mentor_id
            WHERE request.id = $1
              AND mentor.telegram_user_id IS NOT NULL
              AND request.status IN ('submitted', 'matching', 'contacted')
            ON CONFLICT DO NOTHING
            """,
            request_id,
        )
        await connection.execute(
            """
            INSERT INTO mentorship_notification_outbox (
                request_id, recipient_kind, recipient_chat_id
            )
            SELECT DISTINCT request.id, 'manager', assignment.user_id
            FROM mentorship_requests AS request
            LEFT JOIN mentors AS mentor ON mentor.id = request.mentor_id
            JOIN community_role_assignments AS assignment
              ON assignment.role = 'mentorship_manager'
             AND (
                 (assignment.scope_type = 'platform' AND assignment.scope_id IS NULL)
                 OR (assignment.scope_type = 'community'
                     AND assignment.scope_id = COALESCE(mentor.community_id, 1))
             )
            WHERE request.id = $1
            ON CONFLICT DO NOTHING
            """,
            request_id,
        )
        await connection.execute(
            """
            INSERT INTO mentorship_notification_outbox (
                request_id, recipient_kind, recipient_chat_id, message_thread_id
            )
            SELECT request.id, 'group', settings.notification_chat_id,
                   settings.notification_thread_id
            FROM mentorship_requests AS request
            LEFT JOIN mentors AS mentor ON mentor.id = request.mentor_id
            JOIN mentorship_program_settings AS settings
              ON settings.community_id = COALESCE(mentor.community_id, 1)
            WHERE request.id = $1
              AND settings.notification_chat_id IS NOT NULL
            ON CONFLICT DO NOTHING
            """,
            request_id,
        )

    @staticmethod
    def _admin_request(row: asyncpg.Record) -> AdminMentorshipRequest:
        data = dict(row)
        if isinstance(data.get("stage_history"), str):
            data["stage_history"] = json.loads(data["stage_history"])
        return AdminMentorshipRequest(**data)

    async def get_request(
        self, request_id: int
    ) -> AdminMentorshipRequest | None:
        row = await self.pool.fetchrow(
            f"""
            {MENTORSHIP_REQUEST_SELECT}
            WHERE request.id = $1
            """,
            request_id,
        )
        if row is None:
            return None
        return self._admin_request(row)

    async def list_requests(
        self, *, user_id: int | None = None, status: str | None = None
    ) -> list[AdminMentorshipRequest]:
        rows = await self.pool.fetch(
            f"""
            {MENTORSHIP_REQUEST_SELECT}
            WHERE ($1::bigint IS NULL OR request.user_id = $1)
              AND ($2::text IS NULL OR request.status = $2)
            ORDER BY request.updated_at DESC, request.id DESC
            """,
            user_id,
            status,
        )
        return [self._admin_request(row) for row in rows]

    async def export_requests(self) -> list[dict[str, object]]:
        rows = await self.pool.fetch(
            """
            WITH stages AS (
                SELECT request_id,
                       jsonb_agg(jsonb_build_object(
                           'from_status', from_status,
                           'to_status', to_status,
                           'entered_at', entered_at
                       ) ORDER BY id)::text AS stage_history,
                       (array_agg(to_status ORDER BY id DESC))[1] AS last_status,
                       (array_agg(entered_at ORDER BY id DESC))[1]
                           AS last_stage_entered_at,
                       (count(*) - count(DISTINCT to_status))::integer
                           AS return_count
                FROM mentorship_request_stage_history
                GROUP BY request_id
            )
            SELECT request.*, mentor.slug AS mentor_slug,
                   mentor.display_name AS mentor_name,
                   telegram.username AS user_username,
                   COALESCE(NULLIF(profile.fio, ''),
                       NULLIF(TRIM(CONCAT_WS(' ', telegram.first_name, telegram.last_name)), ''),
                       telegram.username) AS user_name,
                   CASE WHEN stages.last_status = request.status
                       THEN stages.last_stage_entered_at END
                       AS current_stage_entered_at,
                   COALESCE(stages.return_count, 0) AS return_count,
                   COALESCE(stages.stage_history, '[]') AS stage_history
            FROM mentorship_requests AS request
            LEFT JOIN mentors AS mentor ON mentor.id = request.mentor_id
            LEFT JOIN telegram_users AS telegram ON telegram.id = request.user_id
            LEFT JOIN profiles AS profile ON profile.user_id = request.user_id
            LEFT JOIN stages ON stages.request_id = request.id
            ORDER BY request.created_at, request.id
            """
        )
        return [dict(row) for row in rows]

    async def export_mentorship_events(self) -> list[dict[str, object]]:
        rows = await self.pool.fetch(
            """
            SELECT event.id AS event_id, event.user_id, event.occurred_at,
                   event.event_name, event.entity_id AS mentor_id,
                   event.properties->>'mentor_slug' AS mentor_slug,
                   event.properties->>'card_position' AS card_position,
                   event.properties->>'matching' AS matching,
                   event.properties->>'form_element' AS form_element,
                   event.properties->>'visit_id' AS visit_id,
                   event.properties->>'request_id' AS request_id,
                   telegram.username AS user_username,
                   COALESCE(NULLIF(profile.fio, ''),
                       NULLIF(TRIM(CONCAT_WS(' ', telegram.first_name, telegram.last_name)), ''),
                       telegram.username) AS user_name,
                   event.properties::text AS properties_json
            FROM analytics_events AS event
            LEFT JOIN telegram_users AS telegram ON telegram.id = event.user_id
            LEFT JOIN profiles AS profile ON profile.user_id = event.user_id
            WHERE event.community_id = 1
              AND event.event_name IN (
                  'mentorship_section_opened', 'mentor_opened',
                  'mentorship_form_opened', 'mentorship_form_interacted',
                  'mentorship_requested'
              )
            ORDER BY event.occurred_at, event.id
            """
        )
        return [dict(row) for row in rows]

    async def update_request(
        self,
        request_id: int,
        payload: MentorshipRequestUpdate,
        *,
        actor_id: int,
    ) -> AdminMentorshipRequest | None:
        assignments: list[str] = []
        values: list[object] = [request_id]
        for field in payload.model_fields_set:
            values.append(getattr(payload, field))
            assignments.append(f"{field} = ${len(values)}")
        values.append(actor_id)
        assignments.extend(
            [
                f"handled_by = ${len(values)}",
                "updated_at = CURRENT_TIMESTAMP",
            ]
        )
        async with self.pool.acquire() as connection:
            async with connection.transaction():
                result = await connection.execute(
                    f"UPDATE mentorship_requests SET {', '.join(assignments)} WHERE id = $1",  # noqa: S608
                    *values,
                )
                if result == "UPDATE 1" and "mentor_id" in payload.model_fields_set:
                    await self._enqueue_mentorship_notifications(
                        connection,
                        request_id=request_id,
                    )
                if (
                    result == "UPDATE 1"
                    and "status" in payload.model_fields_set
                    and payload.status in {"accepted", "completed", "rejected", "withdrawn"}
                ):
                    await connection.execute(
                        """
                        UPDATE mentorship_notification_outbox
                        SET status = CASE WHEN status = 'sent' THEN status ELSE 'cancelled' END,
                            updated_at = CURRENT_TIMESTAMP
                        WHERE request_id = $1
                        """,
                        request_id,
                    )
        if result != "UPDATE 1":
            return None
        return await self.get_request(request_id)

    async def withdraw_request(self, request_id: int, *, user_id: int) -> bool:
        async with self.pool.acquire() as connection:
            async with connection.transaction():
                result = await connection.execute(
                    """
                    UPDATE mentorship_requests
                    SET status = 'withdrawn', updated_at = CURRENT_TIMESTAMP
                    WHERE id = $1 AND user_id = $2
                      AND status IN ('submitted', 'matching', 'contacted', 'accepted')
                    """,
                    request_id,
                    user_id,
                )
                if result == "UPDATE 1":
                    await connection.execute(
                        """
                        UPDATE mentorship_notification_outbox
                        SET status = CASE WHEN status = 'sent' THEN status ELSE 'cancelled' END,
                            updated_at = CURRENT_TIMESTAMP
                        WHERE request_id = $1
                        """,
                        request_id,
                    )
        return result == "UPDATE 1"

    async def get_program_settings(
        self, *, community_id: int = 1
    ) -> MentorshipProgramSettings:
        row = await self.pool.fetchrow(
            """
            SELECT community_id, notification_chat_id, notification_thread_id,
                   updated_by, updated_at
            FROM mentorship_program_settings
            WHERE community_id = $1
            """,
            community_id,
        )
        if row is None:
            return MentorshipProgramSettings(community_id=community_id)
        return MentorshipProgramSettings(**dict(row))

    async def update_program_settings(
        self,
        payload: MentorshipProgramSettingsUpdate,
        *,
        community_id: int = 1,
        actor_id: int,
    ) -> MentorshipProgramSettings:
        await self.pool.execute(
            """
            INSERT INTO mentorship_program_settings (
                community_id, notification_chat_id, notification_thread_id,
                updated_by, updated_at
            ) VALUES ($1, $2, $3, $4, CURRENT_TIMESTAMP)
            ON CONFLICT (community_id) DO UPDATE
            SET notification_chat_id = EXCLUDED.notification_chat_id,
                notification_thread_id = EXCLUDED.notification_thread_id,
                updated_by = EXCLUDED.updated_by,
                updated_at = CURRENT_TIMESTAMP
            """,
            community_id,
            payload.notification_chat_id,
            payload.notification_thread_id,
            actor_id,
        )
        return await self.get_program_settings(community_id=community_id)

    async def can_manage_mentorship(
        self,
        user_id: int,
        *,
        community_id: int = 1,
    ) -> bool:
        return bool(
            await self.pool.fetchval(
                """
                SELECT EXISTS(
                    SELECT 1
                    FROM community_role_assignments
                    WHERE user_id = $1
                      AND (
                        (role IN ('owner', 'platform_admin')
                            AND scope_type = 'platform' AND scope_id IS NULL)
                        OR (role IN ('community_manager', 'mentorship_manager')
                            AND scope_type = 'community' AND scope_id = $2)
                      )
                )
                """,
                user_id,
                community_id,
            )
        )

    async def claim_notifications(
        self,
        *,
        limit: int = 10,
        max_attempts: int = 5,
        stale_after_seconds: int = 300,
    ) -> list[MentorshipNotification]:
        rows = await self.pool.fetch(
            """
            WITH candidates AS (
                SELECT notification.id
                FROM mentorship_notification_outbox AS notification
                JOIN mentorship_requests AS request
                  ON request.id = notification.request_id
                WHERE notification.attempts < $2
                  AND request.status IN ('submitted', 'matching', 'contacted')
                  AND (
                    (notification.status = 'pending'
                        AND notification.available_at <= CURRENT_TIMESTAMP)
                    OR (notification.status = 'processing'
                        AND notification.locked_at < CURRENT_TIMESTAMP
                            - ($3 * INTERVAL '1 second'))
                  )
                ORDER BY notification.available_at, notification.id
                FOR UPDATE OF notification SKIP LOCKED
                LIMIT $1
            ), claimed AS (
                UPDATE mentorship_notification_outbox AS notification
                SET status = 'processing', attempts = notification.attempts + 1,
                    locked_at = CURRENT_TIMESTAMP, updated_at = CURRENT_TIMESTAMP
                FROM candidates
                WHERE notification.id = candidates.id
                RETURNING notification.id, notification.request_id,
                          notification.attempts,
                          notification.recipient_kind,
                          notification.recipient_chat_id,
                          notification.message_thread_id
            )
            SELECT claimed.id AS notification_id, claimed.request_id,
                   claimed.attempts,
                   claimed.recipient_kind, claimed.recipient_chat_id,
                   claimed.message_thread_id,
                   COALESCE(mentor.display_name, 'Ментор') AS mentor_name,
                   mentor.telegram_user_id AS mentor_telegram_user_id,
                   mentor_telegram.username AS mentor_telegram_username,
                   request.user_id,
                   COALESCE(NULLIF(btrim(profile.public_name), ''),
                       NULLIF(TRIM(CONCAT_WS(' ', telegram.first_name, telegram.last_name)), ''),
                       telegram.username, telegram.id::text) AS user_name,
                   telegram.username AS user_username,
                   request.goal, request.context, request.preferred_format
            FROM claimed
            JOIN mentorship_requests AS request ON request.id = claimed.request_id
            JOIN telegram_users AS telegram ON telegram.id = request.user_id
            LEFT JOIN profiles AS profile ON profile.user_id = request.user_id
            LEFT JOIN mentors AS mentor ON mentor.id = request.mentor_id
            LEFT JOIN telegram_users AS mentor_telegram
              ON mentor_telegram.id = mentor.telegram_user_id
            ORDER BY claimed.id
            """,
            limit,
            max_attempts,
            stale_after_seconds,
        )
        return [MentorshipNotification(**dict(row)) for row in rows]

    async def mark_notification_sent(self, notification_id: int) -> None:
        await self.pool.execute(
            """
            UPDATE mentorship_notification_outbox
            SET status = 'sent', sent_at = CURRENT_TIMESTAMP,
                locked_at = NULL, last_error = '', updated_at = CURRENT_TIMESTAMP
            WHERE id = $1 AND status = 'processing'
            """,
            notification_id,
        )

    async def mark_notification_failed(
        self,
        notification_id: int,
        error: str,
        *,
        max_attempts: int = 5,
    ) -> None:
        await self.pool.execute(
            """
            UPDATE mentorship_notification_outbox
            SET status = CASE WHEN attempts >= $3 THEN 'failed' ELSE 'pending' END,
                available_at = CASE WHEN attempts >= $3 THEN available_at
                    ELSE CURRENT_TIMESTAMP + LEAST(attempts * 30, 600)
                        * INTERVAL '1 second' END,
                locked_at = NULL, last_error = $2,
                updated_at = CURRENT_TIMESTAMP
            WHERE id = $1 AND status = 'processing'
            """,
            notification_id,
            error[:1000],
            max_attempts,
        )

    async def respond_to_request(
        self,
        request_id: int,
        *,
        mentor_user_id: int,
        decision: str,
    ) -> str | None:
        if decision not in {"accepted", "rejected"}:
            raise ValueError("unsupported mentorship decision")
        async with self.pool.acquire() as connection:
            async with connection.transaction():
                current = await connection.fetchval(
                    """
                    SELECT request.status
                    FROM mentorship_requests AS request
                    JOIN mentors AS mentor ON mentor.id = request.mentor_id
                    WHERE request.id = $1 AND mentor.telegram_user_id = $2
                    FOR UPDATE OF request
                    """,
                    request_id,
                    mentor_user_id,
                )
                if current is None:
                    return None
                if current not in {"submitted", "matching", "contacted"}:
                    return f"already:{current}"
                await connection.execute(
                    """
                    UPDATE mentorship_requests
                    SET status = $2, handled_by = $3,
                        updated_at = CURRENT_TIMESTAMP
                    WHERE id = $1
                    """,
                    request_id,
                    decision,
                    mentor_user_id,
                )
                return decision
