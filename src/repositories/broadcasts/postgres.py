from __future__ import annotations

import json
from datetime import datetime
import hashlib

import asyncpg

from community.consents import PERSONAL_DATA_CONSENT_VERSION
from repositories.subscriptions import CLUB_SUBSCRIPTION_COLUMNS

from .models import (
    BroadcastPreview,
    BroadcastRecord,
    BroadcastSummary,
    BroadcastTestGroup,
    ClaimedDelivery,
)


AUDIENCE_COLUMNS = frozenset(
    {
        "coworking",
        "hack_club",
        "design_club",
        "gamedev_club",
        "ai_club",
        "robot_club",
        "acm_club",
        "itam_digest",
    }
)
EVENT_REGISTRANTS_AUDIENCE = "event_registrants"
SERIES_MEMBERS_AUDIENCE = "series_members"
STUDENT_SEGMENT_AUDIENCE = "student_segment"
PERSONAL_AUDIENCE = "personal_username"
EXPLICIT_AUDIENCES = frozenset({
    EVENT_REGISTRANTS_AUDIENCE, SERIES_MEMBERS_AUDIENCE,
    STUDENT_SEGMENT_AUDIENCE, PERSONAL_AUDIENCE,
})

DELIVERY_FAILURE_LABELS = {
    "TelegramForbiddenError": "Получатель недоступен",
    "terminal:recipient_unavailable:forbidden": "Получатель недоступен",
    "terminal:recipient_unavailable:blocked": "Получатель заблокировал бота",
    "terminal:recipient_unavailable:deactivated": "Аккаунт получателя неактивен",
    "terminal:recipient_unavailable:conversation_not_started": "Получатель не начал диалог с ботом",
    "terminal:recipient_unavailable:kicked": "Бот удалён из чата",
    "terminal:TelegramBadRequest": "Telegram отклонил сообщение",
    "terminal:TelegramNotFound": "Telegram не смог выполнить отправку",
    "terminal:TelegramUnauthorizedError": "Ошибка авторизации бота",
    "TelegramNetworkError": "Сетевая ошибка",
    "TelegramRetryAfter": "Превышен лимит отправки Telegram",
    "TelegramServerError": "Сбой Telegram",
}


def _summary(row: asyncpg.Record) -> BroadcastSummary:
    values = dict(row)
    failures = values.get("terminal_failures") or {}
    if isinstance(failures, str):
        failures = json.loads(failures)
    labels: dict[str, int] = {}
    for reason, count in failures.items():
        label = DELIVERY_FAILURE_LABELS.get(reason, "Ошибка доставки")
        labels[label] = labels.get(label, 0) + count
    values["terminal_failures"] = labels
    return BroadcastSummary(**values)


class BroadcastRepositoryPostgres:
    """Transactional broadcast outbox and idempotent per-user deliveries."""

    def __init__(self, pool: asyncpg.Pool) -> None:
        self.pool = pool

    @staticmethod
    def _preview_hash(
        audience: str,
        encoded_filters: str,
        recipient_ids: list[int] | None = None,
    ) -> str:
        recipient_snapshot = ""
        if recipient_ids is not None:
            recipient_snapshot = ":" + ",".join(map(str, recipient_ids))
        return hashlib.sha256(
            f"{audience}:{encoded_filters}{recipient_snapshot}".encode()
        ).hexdigest()

    @staticmethod
    async def _recipient_count(
        connection: asyncpg.Connection | asyncpg.pool.PoolConnectionProxy,
        audience: str,
        filters: dict[str, object] | None = None,
    ) -> int:
        include_alumni = bool((filters or {}).get("alumni_relevant", False))
        if audience in EXPLICIT_AUDIENCES:
            return len(
                await BroadcastRepositoryPostgres._recipient_ids(
                    connection, audience, filters or {}
                )
            )
        if audience == "admins":
            return int(
                await connection.fetchval(
                    """
                    SELECT count(*)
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
                    """,
                    PERSONAL_DATA_CONSENT_VERSION,
                )
            )
        if audience == "all":
            return int(
                await connection.fetchval(
                    """
                    SELECT count(*)
                    FROM subscriptions AS subscription
                    LEFT JOIN profiles AS profile
                      ON profile.user_id = subscription.id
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
            )
        if audience == "coworking":
            return int(
                await connection.fetchval(
                    """
                    SELECT count(*)
                    FROM subscriptions AS subscription
                    LEFT JOIN profiles AS profile
                      ON profile.user_id = subscription.id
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
            )
        if audience not in AUDIENCE_COLUMNS:
            raise ValueError("unknown broadcast audience")
        return int(
            await connection.fetchval(
                f"""
                SELECT count(*)
                FROM subscriptions AS subscription
                LEFT JOIN profiles AS profile
                  ON profile.user_id = subscription.id
                WHERE subscription.{audience} = TRUE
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
        )

    @staticmethod
    async def _recipient_ids(
        connection: asyncpg.Connection | asyncpg.pool.PoolConnectionProxy,
        audience: str,
        filters: dict[str, object],
    ) -> list[int]:
        if audience == PERSONAL_AUDIENCE:
            username = filters.get("username")
            if not isinstance(username, str):
                raise ValueError("Telegram username is required")
            rows = await connection.fetch(
                """
                WITH matches AS (
                    SELECT id FROM telegram_users
                    WHERE lower(username) = $1 AND id > 0
                )
                SELECT id AS user_id FROM matches
                WHERE (SELECT count(*) FROM matches) = 1
                  AND EXISTS (
                    SELECT 1 FROM personal_data_consents
                    WHERE user_id = matches.id AND consent_version = $2
                      AND revoked_at IS NULL
                  )
                """,
                username,
                PERSONAL_DATA_CONSENT_VERSION,
            )
            return [int(row["user_id"]) for row in rows]
        if audience == STUDENT_SEGMENT_AUDIENCE:
            club_id = filters.get("club_id")
            legacy_club = filters.get("legacy_club")
            event_id = filters.get("event_id")
            occurrence_id = filters.get("occurrence_id")
            if legacy_club is not None and legacy_club not in CLUB_SUBSCRIPTION_COLUMNS:
                raise ValueError("unknown Telegram club subscription")
            if club_id is not None and legacy_club is not None:
                raise ValueError("choose one club subscription source")
            if (event_id is None) != (occurrence_id is None):
                raise ValueError("event and occurrence must be selected together")
            if club_id is None and legacy_club is None and event_id is None:
                raise ValueError("choose a club or event")
            rows = await connection.fetch(
                """
                WITH occurrence AS (
                    SELECT o.id, e.id AS event_id, e.participation_policy
                    FROM event_occurrences o JOIN events e ON e.id = o.event_id
                    WHERE o.id = $4 AND e.id = $3 AND o.status <> 'cancelled'
                      AND e.community_id = 1 AND e.status = 'published'
                ), registered AS (
                    SELECT p.user_id FROM event_plans p
                    JOIN occurrence o ON o.id = p.occurrence_id
                    WHERE o.participation_policy = 'open'
                    UNION
                    SELECT a.user_id FROM event_applications a
                    JOIN occurrence o ON o.event_id = a.event_id
                    WHERE a.status = 'approved'
                    UNION
                    SELECT m.user_id FROM event_applications a
                    JOIN occurrence o ON o.event_id = a.event_id
                    JOIN event_team_members m ON m.team_id = a.team_id
                    WHERE a.status = 'approved'
                )
                SELECT p.user_id FROM profiles p
                WHERE NOT p.is_alumni
                  AND NULLIF(btrim(p.educational_group), '') IS NOT NULL
                  AND ($3::bigint IS NULL OR EXISTS (
                    SELECT 1 FROM registered r WHERE r.user_id = p.user_id
                  ))
                  AND ($1::bigint IS NULL OR EXISTS (
                    SELECT 1 FROM content_subscriptions s
                    JOIN clubs c ON c.id = s.target_id AND c.community_id = 1
                    WHERE s.target_type = 'club' AND s.target_id = $1
                      AND s.user_id = p.user_id AND s.notifications_enabled
                  ))
                  AND ($2::text IS NULL OR EXISTS (
                    SELECT 1 FROM subscriptions s WHERE s.id = p.user_id
                      AND to_jsonb(s) ->> $2 = 'true'
                  ))
                  AND EXISTS (
                    SELECT 1 FROM personal_data_consents
                    WHERE user_id = p.user_id AND consent_version = $5
                      AND revoked_at IS NULL
                  )
                ORDER BY p.user_id
                """,
                club_id, legacy_club, event_id, occurrence_id,
                PERSONAL_DATA_CONSENT_VERSION,
            )
            return [int(row["user_id"]) for row in rows]
        if audience == SERIES_MEMBERS_AUDIENCE:
            series_id = filters.get("series_id")
            if (
                not isinstance(series_id, int)
                or isinstance(series_id, bool)
                or series_id <= 0
            ):
                raise ValueError("course members need a series")
            if filters.get("attended_only") is True:
                rows = await connection.fetch(
                    """
                    SELECT DISTINCT attendance.user_id
                    FROM attendance_records AS attendance
                    JOIN event_occurrences AS occurrence
                      ON occurrence.id = attendance.occurrence_id
                    JOIN events AS event ON event.id = occurrence.event_id
                    WHERE event.series_id = $1
                      AND attendance.status = 'confirmed'
                      AND EXISTS (
                        SELECT 1
                        FROM personal_data_consents AS consent
                        WHERE consent.user_id = attendance.user_id
                          AND consent.consent_version = $2
                          AND consent.revoked_at IS NULL
                      )
                    ORDER BY attendance.user_id
                    """,
                    series_id,
                    PERSONAL_DATA_CONSENT_VERSION,
                )
                return [int(row["user_id"]) for row in rows]
            rows = await connection.fetch(
                """
                WITH recipients AS (
                    SELECT subscription.user_id
                    FROM content_subscriptions AS subscription
                    WHERE subscription.target_type = 'series'
                      AND subscription.target_id = $1
                      AND subscription.notifications_enabled
                    UNION
                    SELECT plan.user_id
                    FROM event_plans AS plan
                    JOIN event_occurrences AS occurrence
                      ON occurrence.id = plan.occurrence_id
                    JOIN events AS event ON event.id = occurrence.event_id
                    WHERE event.series_id = $1 AND plan.reminder_enabled
                    UNION
                    SELECT application.user_id
                    FROM event_applications AS application
                    JOIN events AS event ON event.id = application.event_id
                    WHERE event.series_id = $1
                      AND application.status IN ('submitted', 'approved', 'waitlisted')
                    UNION
                    SELECT member.user_id
                    FROM event_applications AS application
                    JOIN event_team_members AS member
                      ON member.team_id = application.team_id
                    JOIN events AS event ON event.id = application.event_id
                    WHERE event.series_id = $1
                      AND application.status IN ('submitted', 'approved', 'waitlisted')
                )
                SELECT user_id
                FROM recipients
                WHERE EXISTS (
                    SELECT 1
                    FROM personal_data_consents AS consent
                    WHERE consent.user_id = recipients.user_id
                      AND consent.consent_version = $2
                      AND consent.revoked_at IS NULL
                )
                ORDER BY user_id
                """,
                series_id,
                PERSONAL_DATA_CONSENT_VERSION,
            )
            return [int(row["user_id"]) for row in rows]
        if audience != EVENT_REGISTRANTS_AUDIENCE:
            raise ValueError("explicit recipients are not supported for this audience")
        event_id = filters.get("event_id")
        occurrence_id = filters.get("occurrence_id")
        if (
            not isinstance(event_id, int)
            or isinstance(event_id, bool)
            or not isinstance(occurrence_id, int)
            or isinstance(occurrence_id, bool)
            or event_id <= 0
            or occurrence_id <= 0
        ):
            raise ValueError("event registrants need an event and occurrence")
        attended_only = filters.get("attended_only") is True
        rows = await connection.fetch(
            """
            WITH valid_occurrence AS (
                SELECT id, event_id
                FROM event_occurrences
                WHERE id = $2 AND event_id = $1
            ), registrants AS (
                SELECT plan.user_id
                FROM event_plans AS plan
                JOIN valid_occurrence AS occurrence
                  ON occurrence.id = plan.occurrence_id
                UNION
                SELECT application.user_id
                FROM event_applications AS application
                JOIN valid_occurrence AS occurrence
                  ON occurrence.event_id = application.event_id
                WHERE application.event_id = $1
                  AND application.status IN ('submitted', 'approved', 'waitlisted')
                UNION
                SELECT member.user_id
                FROM event_applications AS application
                JOIN event_team_members AS member
                  ON member.team_id = application.team_id
                JOIN valid_occurrence AS occurrence
                  ON occurrence.event_id = application.event_id
                WHERE application.event_id = $1
                  AND application.status IN ('submitted', 'approved', 'waitlisted')
            )
            SELECT user_id
            FROM registrants
            WHERE (
                NOT $4
                OR EXISTS (
                    SELECT 1
                    FROM attendance_records AS attendance
                    WHERE attendance.occurrence_id = $2
                      AND attendance.user_id = registrants.user_id
                      AND attendance.status = 'confirmed'
                )
            )
              AND EXISTS (
                SELECT 1
                FROM personal_data_consents AS consent
                WHERE consent.user_id = registrants.user_id
                  AND consent.consent_version = $3
                  AND consent.revoked_at IS NULL
            )
            ORDER BY user_id
            """,
            event_id,
            occurrence_id,
            PERSONAL_DATA_CONSENT_VERSION,
            attended_only,
        )
        return [int(row["user_id"]) for row in rows]

    async def create_preview(
        self,
        *,
        preview_id: str,
        actor_id: int,
        audience: str,
        filters: dict[str, object] | None = None,
        ttl_seconds: int = 600,
    ) -> BroadcastPreview:
        filters = filters or {}
        encoded_filters = json.dumps(filters, ensure_ascii=False, sort_keys=True)
        async with self.pool.acquire() as connection:
            async with connection.transaction():
                preview_recipients = (
                    await self._recipient_ids(connection, audience, filters)
                    if audience in EXPLICIT_AUDIENCES
                    else None
                )
                recipient_count = (
                    len(preview_recipients)
                    if preview_recipients is not None
                    else await self._recipient_count(connection, audience, filters)
                )
                excluded_count = 0
                if (
                    audience != "admins"
                    and audience not in EXPLICIT_AUDIENCES
                    and not bool(filters.get("alumni_relevant", False))
                ):
                    inclusive_filters = {**filters, "alumni_relevant": True}
                    inclusive_count = await self._recipient_count(
                        connection, audience, inclusive_filters
                    )
                    excluded_count = max(inclusive_count - recipient_count, 0)
                filter_hash = self._preview_hash(
                    audience, encoded_filters, preview_recipients
                )
                row = await connection.fetchrow(
                    """
                    INSERT INTO broadcast_previews (
                        id, created_by, audience, filters, filter_hash,
                        recipient_count, excluded_count, expires_at
                    ) VALUES (
                        $1, $2, $3, $4::jsonb, $5, $6, $7,
                        CURRENT_TIMESTAMP + ($8 * INTERVAL '1 second')
                    )
                    RETURNING id, audience, filters, recipient_count,
                              excluded_count, calculated_at, expires_at
                    """,
                    preview_id,
                    actor_id,
                    audience,
                    encoded_filters,
                    filter_hash,
                    recipient_count,
                    excluded_count,
                    ttl_seconds,
                )
        assert row is not None
        values = dict(row)
        if isinstance(values["filters"], str):
            values["filters"] = json.loads(values["filters"])
        return BroadcastPreview(**values)

    async def enqueue_from_preview(
        self,
        *,
        broadcast_id: str,
        preview_id: str,
        idempotency_key: str,
        actor_id: int,
        audience: str,
        message: str,
        run_at: datetime,
        disable_notification: bool = False,
        verified_user_id: int | None = None,
    ) -> tuple[bool, str]:
        async with self.pool.acquire() as connection:
            async with connection.transaction():
                preview = await connection.fetchrow(
                    """
                    SELECT * FROM broadcast_previews
                    WHERE id = $1 AND created_by = $2
                    FOR UPDATE
                    """,
                    preview_id,
                    actor_id,
                )
                if preview is None:
                    raise ValueError("broadcast preview not found")
                existing = await connection.fetchrow(
                    "SELECT id, preview_id FROM broadcasts WHERE created_by = $1 AND idempotency_key = $2",
                    actor_id,
                    idempotency_key,
                )
                if existing is not None:
                    if existing["preview_id"] != preview_id:
                        raise ValueError("idempotency key already used for another preview")
                    return False, str(existing["id"])
                if preview["consumed_at"] is not None:
                    raise ValueError("broadcast preview already used")
                if preview["expires_at"] <= datetime.now(preview["expires_at"].tzinfo):
                    raise ValueError("broadcast preview expired")
                if preview["audience"] != audience:
                    raise ValueError("broadcast audience changed after preview")
                preview_filters = preview["filters"]
                if isinstance(preview_filters, str):
                    preview_filters = json.loads(preview_filters)
                explicit_recipients = (
                    await self._recipient_ids(connection, audience, preview_filters)
                    if audience in EXPLICIT_AUDIENCES
                    else []
                )
                current_count = (
                    len(explicit_recipients)
                    if audience in EXPLICIT_AUDIENCES
                    else await self._recipient_count(
                        connection, audience, preview_filters
                    )
                )
                current_filter_hash = self._preview_hash(
                    audience,
                    json.dumps(preview_filters, ensure_ascii=False, sort_keys=True),
                    (
                        explicit_recipients
                        if audience in EXPLICIT_AUDIENCES
                        else None
                    ),
                )
                if current_filter_hash != preview["filter_hash"]:
                    raise ValueError("recipient list changed; calculate preview again")
                if audience in {STUDENT_SEGMENT_AUDIENCE, PERSONAL_AUDIENCE} and not current_count:
                    raise ValueError("Нет доступных получателей")
                if audience == PERSONAL_AUDIENCE and explicit_recipients != [verified_user_id]:
                    raise ValueError("Telegram-адресат изменился; проверьте его ещё раз")
                if current_count != preview["recipient_count"]:
                    raise ValueError("recipient count changed; calculate preview again")
                stored_audience = (
                    "explicit"
                    if audience in EXPLICIT_AUDIENCES
                    else audience
                )
                inserted = await connection.fetchval(
                    """
                    INSERT INTO broadcasts (
                        id, created_by, audience, message, disable_notification,
                        scheduled_at, preview_id, idempotency_key,
                        recipient_count, alumni_relevant
                    ) VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10)
                    ON CONFLICT (created_by, idempotency_key)
                    WHERE idempotency_key IS NOT NULL DO NOTHING
                    RETURNING TRUE
                    """,
                    broadcast_id,
                    actor_id,
                    stored_audience,
                    message,
                    disable_notification,
                    run_at,
                    preview_id,
                    idempotency_key,
                    current_count,
                    bool(preview_filters.get("alumni_relevant", False)),
                )
                if not inserted:
                    raise ValueError("idempotency key already used for another preview")
                if explicit_recipients:
                    await connection.executemany(
                        """
                        INSERT INTO broadcast_deliveries (broadcast_id, user_id)
                        VALUES ($1, $2)
                        ON CONFLICT (broadcast_id, user_id) DO NOTHING
                        """,
                        [
                            (broadcast_id, recipient_id)
                            for recipient_id in explicit_recipients
                        ],
                    )
                await connection.execute(
                    "UPDATE broadcast_previews SET consumed_at = CURRENT_TIMESTAMP WHERE id = $1",
                    preview_id,
                )
                await connection.execute(
                    """
                    INSERT INTO scheduled_jobs (id, kind, run_at, payload)
                    VALUES ($1, 'broadcast', $2, $3::jsonb)
                    ON CONFLICT (id) DO NOTHING
                    """,
                    broadcast_id,
                    run_at,
                    json.dumps({"broadcast_id": broadcast_id}),
                )
                return True, broadcast_id

    async def get_personal_recipient(self, username: str) -> int | None:
        async with self.pool.acquire() as connection:
            ids = await self._recipient_ids(connection, PERSONAL_AUDIENCE, {"username": username})
        return ids[0] if len(ids) == 1 else None

    async def list_student_targets(self) -> dict[str, list[dict]]:
        async with self.pool.acquire() as connection:
            clubs = await connection.fetch(
                "SELECT id, name, title FROM clubs WHERE community_id = 1 AND unit_type = 'club' ORDER BY title"
            )
            occurrences = await connection.fetch(
                """
                SELECT e.id AS event_id, e.title, o.id, o.starts_at
                FROM events e JOIN event_occurrences o ON o.event_id = e.id
                WHERE e.community_id = 1 AND e.status = 'published' AND o.status <> 'cancelled'
                ORDER BY o.starts_at DESC, o.id DESC
                """
            )
        events: dict[int, dict] = {}
        for row in occurrences:
            event = events.setdefault(row["event_id"], {
                "id": row["event_id"], "title": row["title"], "occurrences": [],
            })
            event["occurrences"].append({"id": row["id"], "starts_at": row["starts_at"]})
        return {
            "clubs": [
                {"id": row["id"], "title": row["title"],
                 "legacy_key": row["name"] if row["name"] in CLUB_SUBSCRIPTION_COLUMNS else None}
                for row in clubs
            ],
            "events": list(events.values()),
        }

    async def get_preview_scope(
        self,
        *,
        preview_id: str,
        actor_id: int,
        idempotency_key: str,
    ) -> tuple[str, dict[str, object], str | None] | None:
        row = await self.pool.fetchrow(
            """
            SELECT preview.audience, preview.filters, broadcast.id AS existing_id
            FROM broadcast_previews AS preview
            LEFT JOIN broadcasts AS broadcast
              ON broadcast.preview_id = preview.id AND broadcast.created_by = $2
                AND broadcast.idempotency_key = $3
            WHERE preview.id = $1 AND preview.created_by = $2
              AND (preview.consumed_at IS NULL OR broadcast.id IS NOT NULL)
            """,
            preview_id,
            actor_id,
            idempotency_key,
        )
        if row is None:
            return None
        filters = row["filters"]
        if isinstance(filters, str):
            filters = json.loads(filters)
        return str(row["audience"]), dict(filters), row["existing_id"]

    async def get_broadcast_scope(
        self,
        broadcast_id: str,
    ) -> tuple[str, dict[str, object]] | None:
        row = await self.pool.fetchrow(
            """
            SELECT preview.audience, preview.filters
            FROM broadcasts AS broadcast
            JOIN broadcast_previews AS preview
              ON preview.id = broadcast.preview_id
            WHERE broadcast.id = $1
            """,
            broadcast_id,
        )
        if row is None:
            return None
        filters = row["filters"]
        if isinstance(filters, str):
            filters = json.loads(filters)
        return str(row["audience"]), dict(filters)

    async def enqueue(
        self,
        *,
        broadcast_id: str,
        actor_id: int | None,
        audience: str,
        message: str,
        run_at: datetime,
        disable_notification: bool = False,
        alumni_relevant: bool = False,
    ) -> bool:
        async with self.pool.acquire() as connection:
            async with connection.transaction():
                inserted = await connection.fetchval(
                    """
                    INSERT INTO broadcasts (
                        id,
                        created_by,
                        audience,
                        message,
                        disable_notification,
                        scheduled_at,
                        alumni_relevant
                    )
                    VALUES ($1, $2, $3, $4, $5, $6, $7)
                    ON CONFLICT (id) DO NOTHING
                    RETURNING TRUE
                    """,
                    broadcast_id,
                    actor_id,
                    audience,
                    message,
                    disable_notification,
                    run_at,
                    alumni_relevant,
                )
                if not inserted:
                    return False
                await connection.execute(
                    """
                    INSERT INTO scheduled_jobs (id, kind, run_at, payload)
                    VALUES ($1, 'broadcast', $2, $3::jsonb)
                    ON CONFLICT (id) DO NOTHING
                    """,
                    broadcast_id,
                    run_at,
                    json.dumps({"broadcast_id": broadcast_id}),
                )
                return True

    async def enqueue_explicit(
        self,
        *,
        broadcast_id: str,
        actor_id: int | None,
        user_ids: list[int],
        message: str,
        run_at: datetime,
        disable_notification: bool = False,
        is_test: bool = False,
    ) -> bool:
        async with self.pool.acquire() as connection, connection.transaction():
            return await self.enqueue_explicit_in_transaction(
                connection,
                broadcast_id=broadcast_id,
                actor_id=actor_id,
                user_ids=user_ids,
                message=message,
                run_at=run_at,
                disable_notification=disable_notification,
                is_test=is_test,
            )

    @staticmethod
    async def enqueue_explicit_in_transaction(
        connection: asyncpg.Connection | asyncpg.pool.PoolConnectionProxy,
        *,
        broadcast_id: str,
        actor_id: int | None,
        user_ids: list[int],
        message: str,
        run_at: datetime,
        disable_notification: bool = False,
        is_test: bool = False,
    ) -> bool:
        candidates = sorted({user_id for user_id in user_ids if user_id > 0})
        if not candidates:
            return False
        rows = await connection.fetch(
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
        recipients = [int(row["user_id"]) for row in rows]
        if not recipients:
            return False
        inserted = await connection.fetchval(
            """
            INSERT INTO broadcasts (
                id, created_by, audience, message,
                disable_notification, scheduled_at, recipient_count,
                is_test
            )
            VALUES ($1, $2, 'explicit', $3, $4, $5, $6, $7)
            ON CONFLICT (id) DO UPDATE
            SET created_by = EXCLUDED.created_by,
                message = EXCLUDED.message,
                disable_notification = EXCLUDED.disable_notification,
                scheduled_at = EXCLUDED.scheduled_at,
                status = 'queued',
                recipient_count = EXCLUDED.recipient_count,
                sent_count = 0,
                failed_count = 0,
                started_at = NULL,
                completed_at = NULL,
                updated_at = CURRENT_TIMESTAMP,
                is_test = EXCLUDED.is_test
            WHERE broadcasts.status IN ('queued', 'cancelled')
              AND broadcasts.id LIKE 'community:reminder:%'
              AND broadcasts.idempotency_key IS DISTINCT FROM 'operator-hold:' || broadcasts.id
            RETURNING TRUE
            """,
            broadcast_id,
            actor_id,
            message,
            disable_notification,
            run_at,
            len(recipients),
            is_test,
        )
        if not inserted:
            return False
        await connection.executemany(
            """
            INSERT INTO broadcast_deliveries (broadcast_id, user_id)
            VALUES ($1, $2)
            ON CONFLICT (broadcast_id, user_id) DO NOTHING
            """,
            [(broadcast_id, user_id) for user_id in recipients],
        )
        await connection.execute(
            """
            INSERT INTO scheduled_jobs (id, kind, run_at, payload)
            VALUES ($1, 'broadcast', $2, $3::jsonb)
            ON CONFLICT (id) DO UPDATE
            SET kind = EXCLUDED.kind,
                run_at = EXCLUDED.run_at,
                payload = EXCLUDED.payload,
                status = 'pending',
                attempts = 0,
                locked_at = NULL,
                last_error = NULL,
                updated_at = CURRENT_TIMESTAMP
            WHERE scheduled_jobs.status IN ('pending', 'failed')
            """,
            broadcast_id,
            run_at,
            json.dumps({"broadcast_id": broadcast_id}),
        )
        return True



    async def cancel_many(self, broadcast_ids: list[str]) -> int:
        unique_ids = sorted(set(broadcast_ids))
        if not unique_ids:
            return 0
        async with self.pool.acquire() as connection:
            async with connection.transaction():
                return await self._cancel_many_in_transaction(connection, unique_ids)

    @staticmethod
    async def _cancel_many_in_transaction(
        connection: asyncpg.Connection | asyncpg.pool.PoolConnectionProxy,
        broadcast_ids: list[str],
    ) -> int:
        rows = await connection.fetch(
            """
            UPDATE broadcasts
            SET status = 'cancelled', updated_at = CURRENT_TIMESTAMP
            WHERE id = ANY($1::text[]) AND status = 'queued'
            RETURNING id
            """,
            broadcast_ids,
        )
        cancelled_ids = [str(row["id"]) for row in rows]
        if cancelled_ids:
            await connection.execute(
                """
                DELETE FROM scheduled_jobs
                WHERE id = ANY($1::text[]) AND status = 'pending'
                """,
                cancelled_ids,
            )
        return len(cancelled_ids)

    async def enqueue_explicit_batch(
        self,
        *,
        actor_id: int | None,
        items: list[tuple[str, int, str, datetime]],
        disable_notification: bool = False,
        is_test: bool = False,
    ) -> list[str]:
        if not items:
            return []
        async with self.pool.acquire() as connection, connection.transaction():
            return await self._enqueue_explicit_batch_in_transaction(
                connection,
                actor_id=actor_id,
                items=items,
                disable_notification=disable_notification,
                is_test=is_test,
            )

    async def replace_reminders(
        self,
        *,
        cancel_ids: list[str],
        items: list[tuple[str, int, str, datetime]],
        actor_id: int | None,
        disable_notification: bool = False,
    ) -> list[str]:
        unique_cancel_ids = sorted(set(cancel_ids))
        if not unique_cancel_ids and not items:
            return []
        async with self.pool.acquire() as connection, connection.transaction():
            if unique_cancel_ids:
                await self._cancel_many_in_transaction(connection, unique_cancel_ids)
            if not items:
                return []
            return await self._enqueue_explicit_batch_in_transaction(
                connection,
                actor_id=actor_id,
                items=items,
                disable_notification=disable_notification,
            )

    @staticmethod
    async def _enqueue_explicit_batch_in_transaction(
        connection: asyncpg.Connection | asyncpg.pool.PoolConnectionProxy,
        *,
        actor_id: int | None,
        items: list[tuple[str, int, str, datetime]],
        disable_notification: bool = False,
        is_test: bool = False,
    ) -> list[str]:
        deduped: dict[str, tuple[str, int, str, datetime]] = {}
        for broadcast_id, user_id, message, run_at in items:
            if user_id > 0:
                deduped[broadcast_id] = (broadcast_id, user_id, message, run_at)
        if not deduped:
            return []
        candidates = sorted({user_id for _, user_id, _, _ in deduped.values()})
        consent_rows = await connection.fetch(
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
            """,
            candidates,
            PERSONAL_DATA_CONSENT_VERSION,
        )
        consented = {int(row["user_id"]) for row in consent_rows}
        eligible = [item for item in deduped.values() if item[1] in consented]
        if not eligible:
            return []
        ids = [item[0] for item in eligible]
        messages = [item[2] for item in eligible]
        run_ats = [item[3] for item in eligible]
        inserted_rows = await connection.fetch(
            """
            INSERT INTO broadcasts (
                id, created_by, audience, message,
                disable_notification, scheduled_at, recipient_count,
                is_test
            )
            SELECT item.id, $4, 'explicit', item.message, $5, item.run_at, 1, $6
            FROM unnest($1::text[], $2::text[], $3::timestamptz[])
              AS item(id, message, run_at)
            ON CONFLICT (id) DO UPDATE
            SET created_by = EXCLUDED.created_by,
                message = EXCLUDED.message,
                disable_notification = EXCLUDED.disable_notification,
                scheduled_at = EXCLUDED.scheduled_at,
                status = 'queued',
                recipient_count = EXCLUDED.recipient_count,
                sent_count = 0,
                failed_count = 0,
                started_at = NULL,
                completed_at = NULL,
                updated_at = CURRENT_TIMESTAMP,
                is_test = EXCLUDED.is_test
            WHERE broadcasts.status IN ('queued', 'cancelled')
              AND broadcasts.id LIKE 'community:reminder:%'
              AND broadcasts.idempotency_key IS DISTINCT FROM 'operator-hold:' || broadcasts.id
            RETURNING id
            """,
            ids,
            messages,
            run_ats,
            actor_id,
            disable_notification,
            is_test,
        )
        inserted_ids = {str(row["id"]) for row in inserted_rows}
        if not inserted_ids:
            return []
        created_items = [item for item in eligible if item[0] in inserted_ids]
        created_ids = [item[0] for item in created_items]
        created_user_ids = [item[1] for item in created_items]
        created_run_ats = [item[3] for item in created_items]
        await connection.execute(
            """
            INSERT INTO broadcast_deliveries (broadcast_id, user_id)
            SELECT item.broadcast_id, item.user_id
            FROM unnest($1::text[], $2::bigint[]) AS item(broadcast_id, user_id)
            ON CONFLICT (broadcast_id, user_id) DO NOTHING
            """,
            created_ids,
            created_user_ids,
        )
        await connection.execute(
            """
            INSERT INTO scheduled_jobs (id, kind, run_at, payload)
            SELECT item.id, 'broadcast', item.run_at,
                   jsonb_build_object('broadcast_id', item.id)
            FROM unnest($1::text[], $2::timestamptz[]) AS item(id, run_at)
            ON CONFLICT (id) DO UPDATE
            SET kind = EXCLUDED.kind,
                run_at = EXCLUDED.run_at,
                payload = EXCLUDED.payload,
                status = 'pending',
                attempts = 0,
                locked_at = NULL,
                last_error = NULL,
                updated_at = CURRENT_TIMESTAMP
            WHERE scheduled_jobs.status IN ('pending', 'failed')
            """,
            created_ids,
            created_run_ats,
        )
        return created_ids

    async def cancel(self, broadcast_id: str) -> bool:
        async with self.pool.acquire() as connection:
            async with connection.transaction():
                updated = await connection.execute(
                    """
                    UPDATE broadcasts
                    SET status = 'cancelled', updated_at = CURRENT_TIMESTAMP
                    WHERE id = $1 AND status = 'queued'
                    """,
                    broadcast_id,
                )
                if updated != "UPDATE 1":
                    return False
                await connection.execute(
                    "DELETE FROM scheduled_jobs WHERE id = $1 AND status = 'pending'",
                    broadcast_id,
                )
                return True

    async def cancel_prefix(self, prefix: str) -> int:
        async with self.pool.acquire() as connection:
            async with connection.transaction():
                rows = await connection.fetch(
                    """
                    UPDATE broadcasts
                    SET status = 'cancelled', updated_at = CURRENT_TIMESTAMP
                    WHERE id LIKE $1 AND status = 'queued'
                    RETURNING id
                    """,
                    f"{prefix}%",
                )
                if rows:
                    await connection.executemany(
                        "DELETE FROM scheduled_jobs WHERE id = $1 AND status = 'pending'",
                        [(row["id"],) for row in rows],
                    )
                return len(rows)

    async def list_pending(self, audience: str) -> dict[str, datetime]:
        rows = await self.pool.fetch(
            """
            SELECT id, scheduled_at
            FROM broadcasts
            WHERE audience = $1 AND status = 'queued'
            ORDER BY scheduled_at
            """,
            audience,
        )
        return {row["id"]: row["scheduled_at"] for row in rows}

    async def get(self, broadcast_id: str) -> BroadcastRecord | None:
        row = await self.pool.fetchrow(
            """
            SELECT
                id,
                created_by,
                audience,
                message,
                disable_notification,
                scheduled_at,
                status,
                alumni_relevant
            FROM broadcasts
            WHERE id = $1
            """,
            broadcast_id,
        )
        return BroadcastRecord(**dict(row)) if row is not None else None

    async def list_recent(self, limit: int = 50) -> list[BroadcastSummary]:
        rows = await self.pool.fetch(
            """
            SELECT broadcast.id, broadcast.audience, broadcast.message,
                   broadcast.scheduled_at, broadcast.status,
                   broadcast.recipient_count, broadcast.sent_count,
                   broadcast.failed_count, broadcast.is_test,
                   broadcast.alumni_relevant,
                   COALESCE(failures.reasons, '{}'::jsonb) AS terminal_failures
            FROM broadcasts AS broadcast
            LEFT JOIN LATERAL (
                SELECT jsonb_object_agg(reason, failures) AS reasons
                FROM (
                    SELECT COALESCE(NULLIF(last_error, ''), 'unknown') AS reason,
                           count(*)::int AS failures
                    FROM broadcast_deliveries
                    WHERE broadcast_id = broadcast.id AND status = 'failed'
                    GROUP BY COALESCE(NULLIF(last_error, ''), 'unknown')
                ) AS grouped
            ) AS failures ON TRUE
            WHERE broadcast.is_test = FALSE
            ORDER BY broadcast.created_at DESC
            LIMIT $1
            """,
            limit,
        )
        return [_summary(row) for row in rows]

    async def list_recent_for_event(
        self,
        event_id: int,
        limit: int = 50,
    ) -> list[BroadcastSummary]:
        rows = await self.pool.fetch(
            """
            SELECT broadcast.id, broadcast.audience, broadcast.message,
                   broadcast.scheduled_at, broadcast.status,
                   broadcast.recipient_count, broadcast.sent_count,
                   broadcast.failed_count, broadcast.is_test,
                   broadcast.alumni_relevant,
                   COALESCE(failures.reasons, '{}'::jsonb) AS terminal_failures
            FROM broadcasts AS broadcast
            JOIN broadcast_previews AS preview
              ON preview.id = broadcast.preview_id
            LEFT JOIN LATERAL (
                SELECT jsonb_object_agg(reason, failures) AS reasons
                FROM (
                    SELECT COALESCE(NULLIF(last_error, ''), 'unknown') AS reason,
                           count(*)::int AS failures
                    FROM broadcast_deliveries
                    WHERE broadcast_id = broadcast.id AND status = 'failed'
                    GROUP BY COALESCE(NULLIF(last_error, ''), 'unknown')
                ) AS grouped
            ) AS failures ON TRUE
            WHERE broadcast.is_test = FALSE
              AND preview.audience = 'event_registrants'
              AND preview.filters ->> 'event_id' = $1::text
            ORDER BY broadcast.created_at DESC
            LIMIT $2
            """,
            str(event_id),
            limit,
        )
        return [_summary(row) for row in rows]

    async def get_summary(self, broadcast_id: str) -> BroadcastSummary | None:
        row = await self.pool.fetchrow(
            """
            SELECT broadcast.id, broadcast.audience, broadcast.message,
                   broadcast.scheduled_at, broadcast.status,
                   broadcast.recipient_count, broadcast.sent_count,
                   broadcast.failed_count, broadcast.is_test,
                   broadcast.alumni_relevant,
                   COALESCE(failures.reasons, '{}'::jsonb) AS terminal_failures
            FROM broadcasts AS broadcast
            LEFT JOIN LATERAL (
                SELECT jsonb_object_agg(reason, failures) AS reasons
                FROM (
                    SELECT COALESCE(NULLIF(last_error, ''), 'unknown') AS reason,
                           count(*)::int AS failures
                    FROM broadcast_deliveries
                    WHERE broadcast_id = broadcast.id AND status = 'failed'
                    GROUP BY COALESCE(NULLIF(last_error, ''), 'unknown')
                ) AS grouped
            ) AS failures ON TRUE
            WHERE broadcast.id = $1
            """,
            broadcast_id,
        )
        return _summary(row) if row else None

    async def list_test_groups(self, *, community_id: int) -> list[BroadcastTestGroup]:
        rows = await self.pool.fetch(
            """
            SELECT test_group.id, test_group.community_id, test_group.title,
                   test_group.created_at,
                   COALESCE(
                       array_agg(member.user_id ORDER BY member.user_id)
                           FILTER (WHERE member.user_id IS NOT NULL),
                       ARRAY[]::bigint[]
                   ) AS member_user_ids
            FROM broadcast_test_groups AS test_group
            LEFT JOIN broadcast_test_group_members AS member
              ON member.group_id = test_group.id
            WHERE test_group.community_id = $1
            GROUP BY test_group.id
            ORDER BY test_group.title
            """,
            community_id,
        )
        return [BroadcastTestGroup(**dict(row)) for row in rows]

    async def create_test_group(
        self,
        *,
        community_id: int,
        title: str,
        user_ids: list[int],
        actor_id: int,
    ) -> BroadcastTestGroup:
        members = sorted(set(user_ids))
        if not members:
            raise ValueError("test group needs at least one member")
        async with self.pool.acquire() as connection:
            async with connection.transaction():
                existing = await connection.fetchval(
                    "SELECT count(*) FROM telegram_users WHERE id = ANY($1::bigint[])",
                    members,
                )
                if existing != len(members):
                    raise ValueError("one or more test group users do not exist")
                try:
                    group_id = await connection.fetchval(
                        """
                        INSERT INTO broadcast_test_groups (
                            community_id, title, created_by
                        ) VALUES ($1, $2, $3)
                        RETURNING id
                        """,
                        community_id,
                        title,
                        actor_id,
                    )
                except asyncpg.UniqueViolationError as error:
                    raise ValueError("test group title already exists") from error
                await connection.executemany(
                    """
                    INSERT INTO broadcast_test_group_members (group_id, user_id)
                    VALUES ($1, $2)
                    """,
                    [(group_id, member_id) for member_id in members],
                )
        groups = await self.list_test_groups(community_id=community_id)
        return next(group for group in groups if group.id == group_id)

    async def test_group_members(
        self,
        *,
        group_id: int,
        community_id: int,
    ) -> list[int]:
        rows = await self.pool.fetch(
            """
            SELECT member.user_id
            FROM broadcast_test_group_members AS member
            JOIN broadcast_test_groups AS test_group ON test_group.id = member.group_id
            WHERE member.group_id = $1 AND test_group.community_id = $2
            ORDER BY member.user_id
            """,
            group_id,
            community_id,
        )
        return [row["user_id"] for row in rows]

    async def start(self, broadcast_id: str, user_ids: list[int]) -> bool:
        async with self.pool.acquire() as connection:
            async with connection.transaction():
                status = await connection.fetchval(
                    "SELECT status FROM broadcasts WHERE id = $1 FOR UPDATE",
                    broadcast_id,
                )
                if status is None or status in {
                    "cancelled",
                    "completed",
                    "completed_with_errors",
                    "failed",
                }:
                    return False
                if status == "queued" and user_ids:
                    await connection.executemany(
                        """
                        INSERT INTO broadcast_deliveries (broadcast_id, user_id)
                        VALUES ($1, $2)
                        ON CONFLICT (broadcast_id, user_id) DO NOTHING
                        """,
                        [(broadcast_id, user_id) for user_id in set(user_ids)],
                    )
                await connection.execute(
                    """
                    UPDATE broadcast_deliveries AS delivery
                    SET status = 'skipped',
                        locked_at = NULL,
                        last_error = 'personal_data_consent_required'
                    WHERE delivery.broadcast_id = $1
                      AND delivery.status <> 'sent'
                      AND (
                          EXISTS (
                              SELECT 1
                              FROM broadcasts AS broadcast
                              WHERE broadcast.id = delivery.broadcast_id
                                AND broadcast.audience <> 'coworking'
                          )
                          OR EXISTS (
                              SELECT 1
                              FROM broadcasts AS broadcast
                              WHERE broadcast.id = delivery.broadcast_id
                                AND broadcast.audience = 'coworking'
                                AND EXISTS (
                                    SELECT 1
                                    FROM personal_data_consents AS any_consent
                                    WHERE any_consent.user_id = delivery.user_id
                                      AND any_consent.consent_version = $2
                                )
                          )
                      )
                      AND NOT EXISTS (
                          SELECT 1
                          FROM personal_data_consents AS consent
                          WHERE consent.user_id = delivery.user_id
                            AND consent.consent_version = $2
                            AND consent.revoked_at IS NULL
                      )
                    """,
                    broadcast_id,
                    PERSONAL_DATA_CONSENT_VERSION,
                )
                await connection.execute(
                    """
                    UPDATE broadcasts
                    SET
                        status = 'running',
                        recipient_count = (
                            SELECT count(*)
                            FROM broadcast_deliveries
                            WHERE broadcast_id = $1 AND status <> 'skipped'
                        ),
                        started_at = COALESCE(started_at, CURRENT_TIMESTAMP),
                        updated_at = CURRENT_TIMESTAMP
                    WHERE id = $1
                    """,
                    broadcast_id,
                )
                return True

    async def fail(self, broadcast_id: str) -> None:
        await self.pool.execute(
            """
            UPDATE broadcasts
            SET
                status = 'failed',
                completed_at = CURRENT_TIMESTAMP,
                updated_at = CURRENT_TIMESTAMP
            WHERE id = $1
                AND status NOT IN ('completed', 'completed_with_errors', 'cancelled')
            """,
            broadcast_id,
        )

    async def claim_deliveries(
        self,
        broadcast_id: str,
        *,
        limit: int,
        max_attempts: int,
        stale_after_seconds: float = 300.0,
    ) -> list[ClaimedDelivery]:
        async with self.pool.acquire() as connection:
            async with connection.transaction():
                await connection.execute(
                    """
                    UPDATE broadcast_deliveries AS delivery
                    SET status = 'skipped',
                        locked_at = NULL,
                        last_error = 'personal_data_consent_required'
                    WHERE delivery.broadcast_id = $1
                      AND delivery.status <> 'sent'
                      AND (
                          EXISTS (
                              SELECT 1
                              FROM broadcasts AS broadcast
                              WHERE broadcast.id = delivery.broadcast_id
                                AND broadcast.audience <> 'coworking'
                          )
                          OR EXISTS (
                              SELECT 1
                              FROM broadcasts AS broadcast
                              WHERE broadcast.id = delivery.broadcast_id
                                AND broadcast.audience = 'coworking'
                                AND EXISTS (
                                    SELECT 1
                                    FROM personal_data_consents AS any_consent
                                    WHERE any_consent.user_id = delivery.user_id
                                      AND any_consent.consent_version = $2
                                )
                          )
                      )
                      AND NOT EXISTS (
                          SELECT 1
                          FROM personal_data_consents AS consent
                          WHERE consent.user_id = delivery.user_id
                            AND consent.consent_version = $2
                            AND consent.revoked_at IS NULL
                      )
                    """,
                    broadcast_id,
                    PERSONAL_DATA_CONSENT_VERSION,
                )
                # Another run can learn of a block after this audience was frozen.
                # Keep terminal failures intact for finish() and never cancel a live send.
                await connection.execute(
                    """
                    UPDATE broadcast_deliveries AS d
                    SET status = 'skipped', locked_at = NULL,
                        last_error = 'coworking_recipient_ineligible'
                    FROM broadcasts AS b
                    WHERE d.broadcast_id = $1 AND b.id = d.broadcast_id
                      AND b.audience = 'coworking' AND NOT b.is_test
                      AND (
                          d.status = 'pending'
                          OR (d.status = 'failed' AND d.attempts < $2
                              AND NOT COALESCE(d.last_error LIKE 'terminal:%'
                                  OR d.last_error = 'TelegramForbiddenError', FALSE))
                          OR (d.status = 'sending'
                              AND d.locked_at < CURRENT_TIMESTAMP - ($3 * INTERVAL '1 second'))
                      )
                      AND NOT EXISTS (
                          SELECT FROM subscriptions AS s
                          WHERE s.id = d.user_id AND s.coworking
                            AND s.coworking_unavailable_reason IS NULL
                      )
                    """,
                    broadcast_id,
                    max_attempts,
                    stale_after_seconds,
                )
                rows = await connection.fetch(
                    """
                    WITH candidates AS (
                        SELECT broadcast_id, user_id
                        FROM broadcast_deliveries
                        WHERE
                            broadcast_id = $1
                            AND attempts < $3
                            AND NOT (status = 'failed' AND COALESCE(
                                last_error LIKE 'terminal:%'
                                OR last_error = 'TelegramForbiddenError', FALSE))
                            AND (
                                status IN ('pending', 'failed')
                                OR (
                                    status = 'sending'
                                    AND locked_at < CURRENT_TIMESTAMP
                                        - ($4 * INTERVAL '1 second')
                                )
                            )
                        ORDER BY user_id
                        FOR UPDATE SKIP LOCKED
                        LIMIT $2
                    )
                    UPDATE broadcast_deliveries AS deliveries
                    SET
                        status = 'sending',
                        attempts = attempts + 1,
                        locked_at = statement_timestamp(),
                        last_error = NULL
                    FROM candidates
                    WHERE
                        deliveries.broadcast_id = candidates.broadcast_id
                        AND deliveries.user_id = candidates.user_id
                    RETURNING
                        deliveries.broadcast_id,
                        deliveries.user_id,
                        deliveries.attempts
                    """,
                    broadcast_id,
                    limit,
                    max_attempts,
                    stale_after_seconds,
                )
        return [ClaimedDelivery(**dict(row)) for row in rows]

    async def mark_sent(self, broadcast_id: str, user_id: int) -> None:
        await self.pool.execute(
            """
            UPDATE broadcast_deliveries
            SET
                status = 'sent',
                sent_at = CURRENT_TIMESTAMP,
                locked_at = NULL,
                last_error = NULL
            WHERE broadcast_id = $1 AND user_id = $2
            """,
            broadcast_id,
            user_id,
        )

    async def mark_failed(self, broadcast_id: str, user_id: int, error: str) -> None:
        if error in {
            "terminal:recipient_unavailable:blocked",
            "terminal:recipient_unavailable:deactivated",
        }:
            # Record the failed attempt and pause delivery atomically. A private
            # interaction after this attempt began wins over a late error response.
            await self.pool.execute(
                """
                WITH attempt AS (
                    SELECT broadcast_id, user_id, locked_at
                    FROM broadcast_deliveries
                    WHERE broadcast_id = $1 AND user_id = $2 AND status = 'sending'
                    FOR UPDATE
                ), failed AS (
                    UPDATE broadcast_deliveries AS d
                    SET status = 'failed', locked_at = NULL, last_error = $3
                    FROM attempt AS a
                    WHERE d.broadcast_id = a.broadcast_id AND d.user_id = a.user_id
                    RETURNING a.broadcast_id, a.user_id, a.locked_at
                )
                UPDATE subscriptions AS s
                SET coworking_unavailable_reason = split_part($3, ':', 3),
                    coworking_delivery_updated_at = clock_timestamp()
                FROM failed AS f JOIN broadcasts AS b ON b.id = f.broadcast_id
                WHERE s.id = f.user_id AND b.audience = 'coworking' AND NOT b.is_test
                  AND (s.coworking_delivery_updated_at IS NULL
                       OR s.coworking_delivery_updated_at <= f.locked_at)
                """,
                broadcast_id,
                user_id,
                error,
            )
            return
        await self.pool.execute(
            """
            UPDATE broadcast_deliveries
            SET status = 'failed', locked_at = NULL, last_error = $3
            WHERE broadcast_id = $1 AND user_id = $2
            """,
            broadcast_id,
            user_id,
            error[:2000],
        )

    async def requeue_delivery(
        self,
        broadcast_id: str,
        user_id: int,
        *,
        error: str | None = None,
    ) -> None:
        await self.pool.execute(
            """
            UPDATE broadcast_deliveries
            SET
                status = 'pending',
                attempts = GREATEST(attempts - 1, 0),
                locked_at = NULL,
                last_error = $3
            WHERE broadcast_id = $1 AND user_id = $2 AND status = 'sending'
            """,
            broadcast_id,
            user_id,
            error[:2000] if error is not None else None,
        )

    async def release_scheduled_job(self, broadcast_id: str) -> None:
        await self.pool.execute(
            """
            UPDATE scheduled_jobs
            SET
                status = 'pending',
                attempts = GREATEST(attempts - 1, 0),
                locked_at = NULL,
                updated_at = CURRENT_TIMESTAMP
            WHERE id = $1 AND status = 'running'
            """,
            broadcast_id,
        )

    async def finish(self, broadcast_id: str, max_attempts: int) -> tuple[int, int]:
        row = await self.pool.fetchrow(
            """
            WITH counts AS (
                SELECT
                    count(*) FILTER (WHERE status = 'sent')::integer AS sent_count,
                    count(*) FILTER (
                        WHERE status = 'failed' AND (attempts >= $2 OR COALESCE(
                            last_error LIKE 'terminal:%'
                            OR last_error = 'TelegramForbiddenError', FALSE))
                    )::integer AS failed_count,
                    count(*) FILTER (
                        WHERE
                            status IN ('pending', 'sending')
                            OR (status = 'failed' AND attempts < $2 AND NOT COALESCE(
                                last_error LIKE 'terminal:%'
                                OR last_error = 'TelegramForbiddenError', FALSE))
                    )::integer AS remaining_count
                FROM broadcast_deliveries
                WHERE broadcast_id = $1
            )
            UPDATE broadcasts AS broadcasts
            SET
                status = CASE
                    WHEN counts.failed_count > 0
                        THEN 'completed_with_errors'
                    ELSE 'completed'
                END,
                sent_count = counts.sent_count,
                failed_count = counts.failed_count,
                completed_at = CURRENT_TIMESTAMP,
                updated_at = CURRENT_TIMESTAMP
            FROM counts
            WHERE broadcasts.id = $1 AND counts.remaining_count = 0
            RETURNING broadcasts.sent_count, broadcasts.failed_count
            """,
            broadcast_id,
            max_attempts,
        )
        if row is None:
            raise RuntimeError(
                f"Broadcast {broadcast_id} still has unfinished deliveries"
            )
        return row["sent_count"], row["failed_count"]

    async def recipient_unavailable_count(self, broadcast_id: str) -> int:
        return int(await self.pool.fetchval(
            """SELECT count(*) FROM broadcast_deliveries
               WHERE broadcast_id = $1 AND status = 'failed'
                 AND (last_error = 'TelegramForbiddenError'
                      OR last_error LIKE 'terminal:recipient_unavailable:%')""",
            broadcast_id,
        ))
