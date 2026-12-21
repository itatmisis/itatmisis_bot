from __future__ import annotations

from datetime import datetime
from typing import Literal, cast
from uuid import UUID

import asyncpg

from community.application_identity import with_registration_identity
from community.attendance import (
    CheckinSchedule,
    ScheduledCheckin,
    NamedCheckinDisplay,
    AttendanceExportRecord,
    AttendanceExportScope,
    AttendanceConflict,
    AttendanceDisplayLinkRecord,
    AttendanceNotFound,
    AttendanceResult,
    AttendanceRecordView,
    AttendanceSession,
    GroupLeaderboardEntry,
    LeaderboardEntry,
    PointsAccount,
    PointsEntry,
    QrPayload,
    UserLookup,
)


def _session(row: asyncpg.Record) -> AttendanceSession:
    raw_status = row["status"]
    status = {"scheduled": "open", "ready": "closed"}.get(raw_status, raw_status)
    return AttendanceSession(
        id=row["id"],
        occurrence_id=row["occurrence_id"],
        event_id=row["event_id"],
        community_id=row["community_id"],
        campaign_id=row["campaign_id"],
        series_id=row["series_id"],
        status=cast(Literal["open", "closed"], status),
        challenge_version=row["challenge_version"],
        challenge_nonce=row["challenge_nonce"],
        opened_at=row["opened_at"],
        closes_at=row["closes_at"],
        closed_at=row["closed_at"],
    )


def _display_link(row: asyncpg.Record) -> AttendanceDisplayLinkRecord:
    return AttendanceDisplayLinkRecord(
        id=row["id"],
        occurrence_id=row["occurrence_id"],
        token_nonce=row["token_nonce"],
        created_at=row["created_at"],
        expires_at=row["expires_at"],
    )


SESSION_SELECT = """
    SELECT
        session.*,
        occurrence.event_id,
        event.community_id,
        event.campaign_id,
        event.series_id
    FROM attendance_sessions AS session
    JOIN event_occurrences AS occurrence ON occurrence.id = session.occurrence_id
    JOIN events AS event ON event.id = occurrence.event_id
"""


# Bound parameters: $2 is the attendee (NULL when analytics is off). Membership
# uses the same active statuses as registration and includes a team's non-captains.
_ACTIVE_APPLICATION = """
    CASE WHEN $2::bigint IS NULL THEN false ELSE EXISTS (
        SELECT 1 FROM event_applications a
        WHERE a.event_id = event.id AND a.status IN ('submitted', 'approved', 'waitlisted')
          AND (a.user_id = $2 OR EXISTS (
              SELECT 1 FROM event_team_members m
              WHERE m.team_id = a.team_id AND m.user_id = $2
          ))
    ) END AS has_active_application
"""


class PostgresAttendanceRepository:
    def __init__(self, pool: asyncpg.Pool, *, track_outcomes: bool = False) -> None:
        self.pool = pool
        self.track_outcomes = track_outcomes


    async def list_scheduled_checkins(self, occurrence_id: int) -> list[ScheduledCheckin]:
        rows = await self.pool.fetch("""
            SELECT schedule_key AS key, schedule_label AS label, schedule_anchor AS anchor,
                   offset_minutes, duration_minutes, opened_at, closes_at
            FROM attendance_sessions
            WHERE occurrence_id = $1 AND status IN ('ready', 'scheduled')
            ORDER BY id
        """, occurrence_id)
        return [ScheduledCheckin(**row) for row in rows]

    async def save_scheduled_checkin(self, occurrence_id: int, key: UUID, schedule: CheckinSchedule, actor_id: int) -> None:
        async with self.pool.acquire() as connection, connection.transaction():
            # Serialize with occurrence reschedules so the trigger reads its latest dates.
            exists = await connection.fetchval("""
                SELECT o.id FROM event_occurrences o JOIN events e ON e.id = o.event_id
                WHERE o.id = $1 AND o.status <> 'cancelled' AND e.status IN ('draft','published')
                FOR UPDATE OF o
            """, occurrence_id)
            if exists is None:
                raise AttendanceNotFound("Дата мероприятия недоступна")
            saved = await connection.fetchval("""
                INSERT INTO attendance_sessions AS s (
                    occurrence_id, status, schedule_key, schedule_label, schedule_anchor,
                    offset_minutes, duration_minutes, challenge_nonce, opened_by
                ) VALUES ($1, 'scheduled', $2, $3, $4, $5, $6, gen_random_uuid()::text, $7)
                ON CONFLICT (schedule_key) DO UPDATE SET
                    schedule_label = EXCLUDED.schedule_label, schedule_anchor = EXCLUDED.schedule_anchor,
                    offset_minutes = EXCLUDED.offset_minutes, duration_minutes = EXCLUDED.duration_minutes,
                    challenge_version = s.challenge_version + 1
                WHERE s.occurrence_id = EXCLUDED.occurrence_id AND s.status IN ('ready', 'scheduled')
                RETURNING id
            """, occurrence_id, key, schedule.label.strip(), schedule.anchor,
                schedule.offset_minutes, schedule.duration_minutes, actor_id)
            if saved is None:
                raise AttendanceConflict("Чекин уже завершён или удалён")

    async def remove_scheduled_checkin(self, occurrence_id: int, key: UUID) -> bool:
        result = await self.pool.execute("""
            UPDATE attendance_sessions SET status = 'closed', closed_at = CURRENT_TIMESTAMP
            WHERE occurrence_id = $1 AND schedule_key = $2 AND status IN ('ready', 'scheduled')
        """, occurrence_id, key)
        return result == "UPDATE 1"

    async def change_display_state(self, key: UUID, *, opened: bool, version: int) -> bool:
        changed = await self.pool.fetchval("""
            UPDATE attendance_sessions s
            SET status = CASE WHEN $2 THEN 'scheduled' ELSE 'ready' END,
                opened_at = CASE WHEN $2 THEN CURRENT_TIMESTAMP ELSE s.opened_at END,
                closes_at = CASE WHEN $2 THEN CURRENT_TIMESTAMP + make_interval(mins => s.duration_minutes)
                                 ELSE s.closes_at END,
                closed_at = CASE WHEN $2 THEN NULL ELSE CURRENT_TIMESTAMP END,
                challenge_version = s.challenge_version + 1
            FROM event_occurrences o JOIN events e ON e.id = o.event_id
            WHERE s.occurrence_id = o.id AND s.schedule_key = $1 AND s.challenge_version = $3
              AND s.status IN ('ready','scheduled') AND e.status = 'published'
              AND NOT e.hidden_from_public AND o.status <> 'cancelled'
              AND (s.status = 'scheduled' AND s.closes_at > CURRENT_TIMESTAMP) <> $2
            RETURNING s.id
        """, key, opened, version)
        return changed is not None

    async def scheduled_display(self, key: UUID) -> NamedCheckinDisplay | None:
        row = await self.pool.fetchrow("""
            SELECT s.*, e.id AS event_id, e.community_id, e.campaign_id, e.series_id,
                   e.title, o.place_name, o.starts_at AS lesson_start, o.ends_at AS lesson_end
            FROM attendance_sessions s JOIN event_occurrences o ON o.id = s.occurrence_id
            JOIN events e ON e.id = o.event_id
            WHERE s.schedule_key = $1 AND s.status IN ('ready','scheduled') AND e.status = 'published'
              AND NOT e.hidden_from_public AND o.status <> 'cancelled'
        """, key)
        if row is None:
            return None
        return NamedCheckinDisplay(session=_session(row), title=row["title"], label=row["schedule_label"],
                                  place=row["place_name"], lesson_start=row["lesson_start"],
                                  lesson_end=row["lesson_end"], duration_minutes=row["duration_minutes"])

    async def open_session(
        self,
        *,
        occurrence_id: int,
        opened_by: int,
        challenge_nonce: str,
        closes_at: datetime,
    ) -> AttendanceSession:
        try:
            async with self.pool.acquire() as connection:
                async with connection.transaction():
                    # The partial unique index only looks at status. Retire an
                    # expired row first so it cannot block the next session.
                    await connection.execute(
                        """
                        UPDATE attendance_sessions
                        SET status = 'closed',
                            closed_at = COALESCE(closed_at, closes_at)
                        WHERE occurrence_id = $1
                          AND status = 'open'
                          AND closes_at <= CURRENT_TIMESTAMP
                        """,
                        occurrence_id,
                    )
                    row = await connection.fetchrow(
                        """
                        WITH created AS (
                            INSERT INTO attendance_sessions (
                                occurrence_id,
                                challenge_nonce,
                                opened_by,
                                closes_at
                            )
                            SELECT occurrence.id, $3, $2, $4
                            FROM event_occurrences AS occurrence
                            JOIN events AS event ON event.id = occurrence.event_id
                            WHERE occurrence.id = $1
                              AND occurrence.status <> 'cancelled'
                              AND event.status = 'published'
                            RETURNING *
                        )
                        SELECT
                            created.*,
                            occurrence.event_id,
                            event.community_id,
                            event.campaign_id,
                            event.series_id
                        FROM created
                        JOIN event_occurrences AS occurrence
                          ON occurrence.id = created.occurrence_id
                        JOIN events AS event ON event.id = occurrence.event_id
                        """,
                        occurrence_id,
                        opened_by,
                        challenge_nonce,
                        closes_at,
                    )
        except asyncpg.UniqueViolationError as error:
            raise AttendanceConflict("an attendance session is already open") from error
        if row is None:
            raise AttendanceNotFound("published occurrence not found")
        return _session(row)

    async def close_session(
        self,
        *,
        session_id: int,
        closed_by: int,
        closed_at: datetime,
    ) -> bool:
        result = await self.pool.execute(
            """
            UPDATE attendance_sessions
            SET status = 'closed', closed_at = COALESCE(closed_at, $2)
            WHERE id = $1
            """,
            session_id,
            closed_at,
        )
        return result == "UPDATE 1"

    async def get_session(self, session_id: int) -> AttendanceSession | None:
        row = await self.pool.fetchrow(
            SESSION_SELECT + " WHERE session.id = $1",
            session_id,
        )
        return _session(row) if row else None

    async def get_open_session(
        self,
        occurrence_id: int,
    ) -> AttendanceSession | None:
        row = await self.pool.fetchrow(
            SESSION_SELECT
            + """
            WHERE session.occurrence_id = $1
              AND session.status = 'open'
              AND session.closes_at > CURRENT_TIMESTAMP
            ORDER BY session.opened_at DESC
            LIMIT 1
            """,
            occurrence_id,
        )
        return _session(row) if row else None

    async def create_display_link(
        self,
        *,
        occurrence_id: int,
        created_by: int,
        token_nonce: str,
        expires_at: datetime,
    ) -> AttendanceDisplayLinkRecord:
        row = await self.pool.fetchrow(
            """
            INSERT INTO attendance_display_links (
                occurrence_id, token_nonce, created_by, expires_at
            )
            SELECT occurrence.id, $3, $2, $4
            FROM event_occurrences AS occurrence
            JOIN events AS event ON event.id = occurrence.event_id
            WHERE occurrence.id = $1
              AND occurrence.status <> 'cancelled'
              AND event.status = 'published'
            ON CONFLICT (occurrence_id) DO UPDATE SET
                token_nonce = EXCLUDED.token_nonce,
                created_by = EXCLUDED.created_by,
                created_at = CURRENT_TIMESTAMP,
                expires_at = EXCLUDED.expires_at,
                revoked_by = NULL,
                revoked_at = NULL
            RETURNING id, occurrence_id, token_nonce, created_at, expires_at
            """,
            occurrence_id,
            created_by,
            token_nonce,
            expires_at,
        )
        if row is None:
            raise AttendanceNotFound("published occurrence not found")
        return _display_link(row)

    async def get_display_link(
        self, occurrence_id: int
    ) -> AttendanceDisplayLinkRecord | None:
        row = await self.pool.fetchrow(
            """
            SELECT id, occurrence_id, token_nonce, created_at, expires_at
            FROM attendance_display_links
            WHERE occurrence_id = $1
              AND revoked_at IS NULL
              AND expires_at > CURRENT_TIMESTAMP
            """,
            occurrence_id,
        )
        return _display_link(row) if row else None

    async def revoke_display_link(
        self,
        *,
        occurrence_id: int,
        revoked_by: int,
        revoked_at: datetime,
    ) -> bool:
        result = await self.pool.execute(
            """
            UPDATE attendance_display_links
            SET revoked_by = $2, revoked_at = $3
            WHERE occurrence_id = $1 AND revoked_at IS NULL
            """,
            occurrence_id,
            revoked_by,
            revoked_at,
        )
        return result == "UPDATE 1"

    async def resolve_display_link(
        self,
        *,
        link_id: int,
        token_nonce: str,
    ) -> tuple[
        AttendanceDisplayLinkRecord,
        str,
        datetime,
        datetime,
        str | None,
        AttendanceSession | None,
    ] | None:
        row = await self.pool.fetchrow(
            """
            SELECT link.id, link.occurrence_id, link.token_nonce, link.created_at,
                   link.expires_at,
                   event.title AS event_title,
                   occurrence.starts_at, occurrence.ends_at, occurrence.place_name,
                   session.id AS session_id, session.status AS session_status,
                   session.challenge_version, session.challenge_nonce,
                   session.opened_at, session.closes_at, session.closed_at,
                   event.id AS event_id, event.community_id,
                   event.campaign_id, event.series_id
            FROM attendance_display_links AS link
            JOIN event_occurrences AS occurrence ON occurrence.id = link.occurrence_id
            JOIN events AS event ON event.id = occurrence.event_id
            LEFT JOIN LATERAL (
                SELECT active.*
                FROM attendance_sessions AS active
                WHERE active.occurrence_id = occurrence.id
                  AND active.status = 'open'
                  AND active.closes_at > CURRENT_TIMESTAMP
                ORDER BY active.opened_at DESC
                LIMIT 1
            ) AS session ON TRUE
            WHERE link.id = $1
              AND link.token_nonce = $2
              AND link.revoked_at IS NULL
              AND link.expires_at > CURRENT_TIMESTAMP
              AND event.status = 'published'
              -- A signed display link is the authorization boundary for the
              -- stand screen. Hidden club-stand events must stay out of the
              -- public schedule while their QR screens remain usable.
              AND occurrence.status <> 'cancelled'
            """,
            link_id,
            token_nonce,
        )
        if row is None:
            return None
        record = _display_link(row)
        session = None
        if row["session_id"] is not None:
            session = AttendanceSession(
                id=row["session_id"],
                occurrence_id=row["occurrence_id"],
                event_id=row["event_id"],
                community_id=row["community_id"],
                campaign_id=row["campaign_id"],
                series_id=row["series_id"],
                status=row["session_status"],
                challenge_version=row["challenge_version"],
                challenge_nonce=row["challenge_nonce"],
                opened_at=row["opened_at"],
                closes_at=row["closes_at"],
                closed_at=row["closed_at"],
            )
        return (
            record,
            row["event_title"],
            row["starts_at"],
            row["ends_at"],
            row["place_name"],
            session,
        )

    async def get_occurrence_scope(
        self,
        occurrence_id: int,
    ) -> tuple[int, int, int | None, int | None, int | None] | None:
        row = await self.pool.fetchrow(
            """
            SELECT
                event.community_id,
                event.id AS event_id,
                event.campaign_id,
                event.series_id,
                (
                    SELECT link.club_id
                    FROM activity_clubs AS link
                    WHERE link.entity_type = 'event'
                      AND link.entity_id = event.id
                      AND link.relationship = 'lead'
                    LIMIT 1
                ) AS lead_club_id
            FROM event_occurrences AS occurrence
            JOIN events AS event ON event.id = occurrence.event_id
            WHERE occurrence.id = $1
            """,
            occurrence_id,
        )
        if row is None:
            return None
        return (
            row["community_id"],
            row["event_id"],
            row["campaign_id"],
            row["series_id"],
            row["lead_club_id"],
        )

    async def self_check_in(
        self,
        *,
        payload: QrPayload,
        user_id: int,
        now: datetime,
    ) -> AttendanceResult:
        async with self.pool.acquire() as connection:
            async with connection.transaction():
                session = await connection.fetchrow(
                    f"""
                    SELECT
                        session.*,
                        event.id AS event_id, event.community_id,
                        {_ACTIVE_APPLICATION}, event.campaign_id,
                        event.hidden_from_public, event.status AS event_status, occurrence.status AS occurrence_status,
                        CASE
                            WHEN event.campaign_id IS NULL
                              OR campaign.status IN ('published', 'active')
                            THEN event.base_points
                            ELSE 0
                        END AS base_points
                    FROM attendance_sessions AS session
                    JOIN event_occurrences AS occurrence
                      ON occurrence.id = session.occurrence_id
                    JOIN events AS event ON event.id = occurrence.event_id
                    LEFT JOIN campaigns AS campaign ON campaign.id = event.campaign_id
                    WHERE session.id = $1
                    FOR SHARE OF session
                    """,
                    payload.session_id, user_id if self.track_outcomes else None,
                )
                if session is None:
                    raise AttendanceNotFound("attendance session not found")
                if (
                    session["status"] not in ("open", "scheduled")
                    or session["closes_at"] <= now
                    or session["occurrence_id"] != payload.occurrence_id
                    or session["challenge_version"] != payload.version
                    or session["challenge_nonce"] != payload.nonce
                    or session["hidden_from_public"]
                    or (session["schedule_key"] is not None and (
                        session["opened_at"] > now or session["event_status"] != "published"
                        or session["occurrence_status"] == "cancelled"
                    ))
                ):
                    raise AttendanceConflict(
                        "attendance session or challenge is no longer valid"
                    )
                result = await self._insert_attendance(
                    connection,
                    occurrence_id=payload.occurrence_id,
                    user_id=user_id,
                    session_id=payload.session_id,
                    source="self_qr",
                    checked_in_by=None,
                    now=now,
                    event_id=session["event_id"],
                    campaign_id=session["campaign_id"],
                    base_points=session["base_points"],
                )

                if self.track_outcomes:
                    result.tracking_community_id = session["community_id"]
                    result.has_active_application = session["has_active_application"]
                if session["schedule_key"] is None:
                    return result
                marked_at = await connection.fetchval("""
                    INSERT INTO attendance_session_marks(session_id, attendance_id, checked_in_at)
                    VALUES ($1, $2, $3) ON CONFLICT DO NOTHING RETURNING checked_in_at
                """, payload.session_id, result.attendance_id, now)
                duplicate = marked_at is None
                if duplicate:
                    marked_at = await connection.fetchval("""
                        SELECT checked_in_at FROM attendance_session_marks
                        WHERE session_id = $1 AND attendance_id = $2
                    """, payload.session_id, result.attendance_id)
                return result.model_copy(update={"already_checked_in": duplicate, "checked_in_at": marked_at})

    async def manual_check_in(
        self,
        *,
        occurrence_id: int,
        user_id: int,
        checked_in_by: int,
        now: datetime,
    ) -> AttendanceResult:
        async with self.pool.acquire() as connection:
            async with connection.transaction():
                occurrence = await connection.fetchrow(
                    f"""
                    SELECT
                        occurrence.id,
                        event.id AS event_id, event.community_id,
                        {_ACTIVE_APPLICATION}, event.campaign_id,
                        CASE
                            WHEN event.campaign_id IS NULL
                              OR campaign.status IN ('published', 'active')
                            THEN event.base_points
                            ELSE 0
                        END AS base_points
                    FROM event_occurrences AS occurrence
                    JOIN events AS event ON event.id = occurrence.event_id
                    LEFT JOIN campaigns AS campaign ON campaign.id = event.campaign_id
                    WHERE occurrence.id = $1
                      AND occurrence.status <> 'cancelled'
                      AND event.status IN ('published', 'archived')
                    FOR UPDATE OF occurrence, event
                    """,
                    occurrence_id, user_id if self.track_outcomes else None,
                )
                if occurrence is None:
                    raise AttendanceNotFound("occurrence not found")
                result = await self._insert_attendance(
                    connection,
                    occurrence_id=occurrence_id,
                    user_id=user_id,
                    session_id=None,
                    source="manual",
                    checked_in_by=checked_in_by,
                    now=now,
                    event_id=occurrence["event_id"],
                    campaign_id=occurrence["campaign_id"],
                    base_points=occurrence["base_points"],
                )
                if self.track_outcomes:
                    result.tracking_community_id = occurrence["community_id"]
                    result.has_active_application = occurrence["has_active_application"]
                return result

    async def _insert_attendance(
        self,
        connection: asyncpg.Connection | asyncpg.pool.PoolConnectionProxy,
        *,
        occurrence_id: int,
        user_id: int,
        session_id: int | None,
        source: str,
        checked_in_by: int | None,
        now: datetime,
        event_id: int,
        campaign_id: int | None,
        base_points: int,
    ) -> AttendanceResult:
        attendance = await connection.fetchrow(
            """
            INSERT INTO attendance_records (
                occurrence_id,
                user_id,
                session_id,
                source,
                checked_in_by,
                checked_in_at
            )
            VALUES ($1, $2, $3, $4, $5, $6)
            ON CONFLICT (occurrence_id, user_id) DO NOTHING
            RETURNING id, checked_in_at, source, status
            """,
            occurrence_id,
            user_id,
            session_id,
            source,
            checked_in_by,
            now,
        )
        already_checked_in = attendance is None
        if attendance is None:
            attendance = await connection.fetchrow(
                """
                SELECT id, checked_in_at, source, status
                FROM attendance_records
                WHERE occurrence_id = $1 AND user_id = $2
                FOR UPDATE
                """,
                occurrence_id,
                user_id,
            )
            if attendance is None:
                raise RuntimeError("attendance conflict row disappeared")
            if attendance["status"] != "confirmed":
                raise AttendanceConflict(
                    "attendance was revoked and requires manual correction"
                )

        awarded_points = 0
        if not already_checked_in and base_points > 0:
            ledger_id = await connection.fetchval(
                """
                INSERT INTO points_ledger (
                    user_id,
                    campaign_id,
                    event_id,
                    occurrence_id,
                    delta,
                    reason,
                    source_type,
                    source_id,
                    created_by
                )
                VALUES ($1, $2, $3, $4, $5, 'attendance', 'attendance', $6, $7)
                ON CONFLICT (user_id, source_type, source_id) DO NOTHING
                RETURNING id
                """,
                user_id,
                campaign_id,
                event_id,
                occurrence_id,
                base_points,
                str(attendance["id"]),
                checked_in_by,
            )
            if ledger_id is not None:
                awarded_points = base_points

        return AttendanceResult(
            attendance_id=attendance["id"],
            occurrence_id=occurrence_id,
            user_id=user_id,
            source=attendance["source"],
            checked_in_at=attendance["checked_in_at"],
            awarded_points=awarded_points,
            already_checked_in=already_checked_in,
        )

    async def revoke_attendance(
        self,
        *,
        attendance_id: int,
        revoked_by: int,
        reason: str,
        now: datetime,
    ) -> bool:
        async with self.pool.acquire() as connection:
            async with connection.transaction():
                attendance = await connection.fetchrow(
                    """
                    SELECT * FROM attendance_records
                    WHERE id = $1
                    FOR UPDATE
                    """,
                    attendance_id,
                )
                if attendance is None:
                    return False
                if attendance["status"] == "revoked":
                    return True
                await connection.execute(
                    """
                    UPDATE attendance_records
                    SET status = 'revoked', revoked_by = $2, revoked_at = $3,
                        revoke_reason = $4
                    WHERE id = $1
                    """,
                    attendance_id,
                    revoked_by,
                    now,
                    reason,
                )
                original = await connection.fetchrow(
                    """
                    SELECT * FROM points_ledger
                    WHERE user_id = $1
                      AND source_type = 'attendance'
                      AND source_id = $2
                      AND reason = 'attendance'
                    FOR UPDATE
                    """,
                    attendance["user_id"],
                    str(attendance_id),
                )
                if original is not None:
                    await connection.execute(
                        """
                        INSERT INTO points_ledger (
                            user_id,
                            campaign_id,
                            event_id,
                            occurrence_id,
                            delta,
                            reason,
                            source_type,
                            source_id,
                            created_by,
                            reversed_entry_id
                        )
                        VALUES (
                            $1, $2, $3, $4, $5, 'attendance_reversal',
                            'reversal', $6, $7, $8
                        )
                        ON CONFLICT (user_id, source_type, source_id) DO NOTHING
                        """,
                        original["user_id"],
                        original["campaign_id"],
                        original["event_id"],
                        original["occurrence_id"],
                        -original["delta"],
                        str(attendance_id),
                        revoked_by,
                        original["id"],
                    )
                await connection.execute(
                    """
                    INSERT INTO points_ledger (
                        user_id,
                        campaign_id,
                        event_id,
                        occurrence_id,
                        delta,
                        reason,
                        source_type,
                        source_id,
                        created_by,
                        reversed_entry_id,
                        created_at
                    )
                    SELECT
                        bonus.user_id,
                        bonus.campaign_id,
                        bonus.event_id,
                        bonus.occurrence_id,
                        -bonus.delta,
                        'event_bonus_reversal',
                        'reversal',
                        'bonus:' || bonus.id::text,
                        $3,
                        bonus.id,
                        $4
                    FROM points_ledger AS bonus
                    WHERE bonus.user_id = $1
                      AND bonus.occurrence_id = $2
                      AND bonus.source_type = 'event_bonus'
                      AND NOT EXISTS (
                          SELECT 1
                          FROM points_ledger AS reversal
                          WHERE reversal.reversed_entry_id = bonus.id
                      )
                    ON CONFLICT (user_id, source_type, source_id) DO NOTHING
                    """,
                    attendance["user_id"],
                    attendance["occurrence_id"],
                    revoked_by,
                    now,
                )
                return True

    async def get_attendance_occurrence_id(self, attendance_id: int) -> int | None:
        return await self.pool.fetchval(
            "SELECT occurrence_id FROM attendance_records WHERE id = $1",
            attendance_id,
        )

    async def list_attendance(
        self,
        *,
        occurrence_id: int,
    ) -> list[AttendanceRecordView]:
        rows = await self.pool.fetch(
            """
            SELECT attendance.id, attendance.occurrence_id, attendance.user_id,
                   COALESCE(NULLIF(btrim(profile.fio), ''),
                            NULLIF(btrim(concat_ws(' ', user_account.first_name,
                                      user_account.last_name)), ''),
                            NULLIF(user_account.username, ''),
                            user_account.id::text) AS display_name,
                   user_account.username, profile.educational_group,
                   application.form_answers, application.form_snapshot,
                   attendance.source, attendance.status,
                   attendance.checked_in_at,
                   ARRAY(SELECT s.schedule_label FROM attendance_session_marks m
                         JOIN attendance_sessions s ON s.id = m.session_id
                         WHERE m.attendance_id = attendance.id ORDER BY m.checked_in_at, s.id) AS checkins
            FROM attendance_records attendance
            JOIN event_occurrences occurrence ON occurrence.id = attendance.occurrence_id
            JOIN telegram_users user_account ON user_account.id = attendance.user_id
            LEFT JOIN profiles profile ON profile.user_id = user_account.id
            LEFT JOIN event_applications application
              ON application.event_id = occurrence.event_id
             AND application.user_id = attendance.user_id
            WHERE attendance.occurrence_id = $1
            ORDER BY attendance.checked_in_at DESC, attendance.id DESC
            """,
            occurrence_id,
        )
        return [AttendanceRecordView(**with_registration_identity(row)) for row in rows]

    async def list_attendance_for_export(
        self, *, scope: AttendanceExportScope, resource_id: int
    ) -> list[AttendanceExportRecord]:
        # Choose only a fixed SQL column; the resource ID remains a parameter.
        column = {"occurrence": "occurrence.id", "event": "event.id", "series": "event.series_id"}[scope]
        rows = await self.pool.fetch(
            f"""
            WITH dates AS (
                SELECT occurrence.id, occurrence.event_id, occurrence.starts_at,
                       GREATEST(occurrence.ends_at, (
                           SELECT MAX(CASE WHEN s.closed_at IS NULL THEN s.closes_at
                                           ELSE LEAST(s.closed_at, s.closes_at) END)
                           FROM attendance_sessions s
                           WHERE s.occurrence_id = occurrence.id
                             AND (s.status IN ('open', 'scheduled') OR s.closed_at IS NOT NULL)
                       )) AS registration_cutoff,
                       NOT EXISTS (
                           SELECT 1 FROM event_occurrences later
                           WHERE later.event_id = occurrence.event_id AND later.status <> 'cancelled'
                             AND (later.ends_at, later.id) > (occurrence.ends_at, occurrence.id)
                       ) AS last_date,
                       event.series_id, event.title,
                       event.status NOT IN ('draft', 'cancelled') AND occurrence.status <> 'cancelled' AS held,
                       event.participation_policy
                FROM event_occurrences AS occurrence JOIN events AS event ON event.id = occurrence.event_id
                WHERE {column} = $1
            ), registrations AS (
                SELECT d.id AS occurrence_id, participant.user_id,
                       CASE WHEN a.status = 'approved' AND participant.registered_at > d.registration_cutoff
                            THEN 'registered_late' ELSE a.status END AS status, 'application' AS kind
                FROM dates d JOIN event_applications a ON a.event_id = d.event_id
                CROSS JOIN LATERAL (
                    SELECT a.user_id, a.created_at AS registered_at
                    UNION ALL
                    SELECT m.user_id, GREATEST(a.created_at, m.joined_at)
                    FROM event_team_members m WHERE m.team_id = a.team_id
                ) participant
                WHERE d.held AND a.status IN ('approved', 'submitted', 'waitlisted')
                  AND (participant.registered_at <= d.registration_cutoff OR d.last_date)
                UNION ALL
                SELECT d.id, enrollment.user_id, 'approved', 'course'
                FROM dates d JOIN event_series series ON series.id = d.series_id AND series.series_type = 'course'
                JOIN content_subscriptions enrollment ON enrollment.target_type = 'series'
                    AND enrollment.target_id = series.id AND enrollment.created_at <= d.registration_cutoff
                WHERE d.held AND d.participation_policy = 'open'
            ), expected AS (
                SELECT DISTINCT ON (occurrence_id, user_id) occurrence_id, user_id, status, kind
                FROM registrations
                ORDER BY occurrence_id, user_id, CASE status WHEN 'approved' THEN 0 WHEN 'registered_late' THEN 1
                                            WHEN 'submitted' THEN 2 ELSE 3 END, kind
            ), visits AS (
                SELECT a.* FROM dates d JOIN attendance_records a ON a.occurrence_id = d.id
            )
            SELECT visits.id, d.id AS occurrence_id, person.id AS user_id,
                   COALESCE(NULLIF(btrim(profile.fio), ''),
                            NULLIF(btrim(concat_ws(' ', person.first_name, person.last_name)), ''),
                            NULLIF(person.username, ''), person.id::text) AS display_name,
                   person.username, profile.educational_group, application.form_answers, application.form_snapshot,
                   COALESCE(visits.source, 'registration') AS source, expected.kind AS registration_kind,
                   COALESCE(visits.status, CASE
                       WHEN expected.status IN ('waitlisted', 'submitted', 'registered_late') THEN expected.status
                       WHEN d.registration_cutoff > CURRENT_TIMESTAMP THEN 'registered'
                       ELSE 'no_checkin'
                   END) AS status,
                   visits.checked_in_at, d.title AS event_title, d.starts_at
            FROM visits FULL JOIN expected USING (occurrence_id, user_id)
            JOIN dates d ON d.id = COALESCE(visits.occurrence_id, expected.occurrence_id)
            JOIN telegram_users person ON person.id = COALESCE(visits.user_id, expected.user_id)
            LEFT JOIN profiles profile ON profile.user_id = person.id
            LEFT JOIN event_applications application ON application.event_id = d.event_id AND application.user_id = person.id
            ORDER BY d.starts_at, d.event_id, d.id, display_name, person.id
            """,
            resource_id,
        )
        return [AttendanceExportRecord(**with_registration_identity(row)) for row in rows]

    async def search_users(self, *, query: str, limit: int) -> list[UserLookup]:
        normalized = query.strip().lstrip("@")
        if not normalized or (not normalized.isdigit() and len(normalized) < 3):
            return []
        bounded_limit = max(1, min(limit, 15))
        rows = await self.pool.fetch(
            """
            SELECT user_account.id,
                   COALESCE(NULLIF(profile.fio, ''),
                            concat_ws(' ', user_account.first_name,
                                      user_account.last_name),
                            user_account.username,
                            user_account.id::text) AS display_name,
                   user_account.username, profile.educational_group
            FROM telegram_users user_account
            LEFT JOIN profiles profile ON profile.user_id = user_account.id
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
            ORDER BY
                CASE WHEN user_account.id::text = $1 THEN 0 ELSE 1 END,
                display_name
            LIMIT $2
            """,
            normalized,
            bounded_limit,
        )
        return [UserLookup(**dict(row)) for row in rows]

    async def grant_bonus(
        self,
        *,
        occurrence_id: int,
        user_id: int,
        points: int,
        reason: str,
        idempotency_key: str,
        created_by: int,
        now: datetime,
    ) -> PointsEntry:
        async with self.pool.acquire() as connection:
            async with connection.transaction():
                event = await connection.fetchrow(
                    """
                    SELECT
                        event.id,
                        event.campaign_id,
                        event.bonus_points_limit,
                        campaign.status AS campaign_status
                    FROM event_occurrences occurrence
                    JOIN events event ON event.id = occurrence.event_id
                    LEFT JOIN campaigns campaign ON campaign.id = event.campaign_id
                    WHERE occurrence.id = $1
                      AND EXISTS (
                          SELECT 1
                          FROM attendance_records attendance
                          WHERE attendance.occurrence_id = occurrence.id
                            AND attendance.user_id = $2
                            AND attendance.status = 'confirmed'
                      )
                    FOR UPDATE OF event
                    """,
                    occurrence_id,
                    user_id,
                )
                if event is None:
                    raise AttendanceNotFound(
                        "confirmed attendance is required for bonus points"
                    )
                if event["campaign_status"] in {"finished", "archived"}:
                    raise AttendanceConflict("campaign points are frozen")
                existing = await connection.fetchrow(
                    """
                    SELECT *
                    FROM points_ledger
                    WHERE user_id = $1
                      AND source_type = 'event_bonus'
                      AND source_id = $2
                    """,
                    user_id,
                    idempotency_key,
                )
                if existing is not None:
                    return PointsEntry(**dict(existing))
                current_bonus = await connection.fetchval(
                    """
                    SELECT COALESCE(SUM(delta), 0)
                    FROM points_ledger
                    WHERE occurrence_id = $1
                      AND user_id = $2
                      AND source_type = 'event_bonus'
                    """,
                    occurrence_id,
                    user_id,
                )
                if points <= 0:
                    raise AttendanceConflict("bonus points must be positive")
                if event["bonus_points_limit"] <= 0:
                    raise AttendanceConflict("bonus points are disabled for this event")
                if current_bonus + points > event["bonus_points_limit"]:
                    raise AttendanceConflict("event bonus limit would be exceeded")
                row = await connection.fetchrow(
                    """
                    INSERT INTO points_ledger (
                        user_id,
                        campaign_id,
                        event_id,
                        occurrence_id,
                        delta,
                        reason,
                        source_type,
                        source_id,
                        created_by,
                        created_at
                    )
                    VALUES ($1, $2, $3, $4, $5, $6, 'event_bonus', $7, $8, $9)
                    ON CONFLICT (user_id, source_type, source_id)
                    DO UPDATE SET source_id = points_ledger.source_id
                    RETURNING *
                    """,
                    user_id,
                    event["campaign_id"],
                    event["id"],
                    occurrence_id,
                    points,
                    reason,
                    idempotency_key,
                    created_by,
                    now,
                )
        assert row is not None
        return PointsEntry(**dict(row))

    async def get_points(
        self,
        *,
        user_id: int,
        campaign_id: int | None,
    ) -> PointsAccount:
        rows = await self.pool.fetch(
            """
            SELECT id, campaign_id, event_id, occurrence_id, delta, reason,
                   source_type, created_at
            FROM points_ledger
            WHERE user_id = $1
              AND ($2::bigint IS NULL OR campaign_id = $2)
            ORDER BY created_at DESC, id DESC
            LIMIT 500
            """,
            user_id,
            campaign_id,
        )
        summary = await self.pool.fetchrow(
            """
            SELECT
                (
                    SELECT COALESCE(SUM(delta), 0)::int
                    FROM points_ledger
                    WHERE user_id = $1
                      AND ($2::bigint IS NULL OR campaign_id = $2)
                ) AS balance,
                (
                    SELECT COUNT(*)::int
                    FROM achievement_awards award
                    JOIN achievement_definitions definition
                      ON definition.id = award.achievement_id
                    WHERE award.user_id = $1
                      AND award.revoked_at IS NULL
                      AND definition.status = 'published'
                ) AS achievement_count
            """,
            user_id,
            campaign_id,
        )
        assert summary is not None
        entries = [PointsEntry(**dict(row)) for row in rows]
        return PointsAccount(
            balance=summary["balance"],
            achievement_count=summary["achievement_count"],
            entries=entries,
        )

    async def get_leaderboard(
        self,
        *,
        campaign_id: int,
        limit: int,
    ) -> list[LeaderboardEntry]:
        rows = await self.pool.fetch(
            """
            SELECT
                ledger.user_id,
                COALESCE(NULLIF(btrim(profile.public_name), ''),
                         NULLIF(btrim(concat_ws(' ', telegram.first_name, telegram.last_name)), ''),
                         telegram.username, telegram.id::text) AS display_name,
                profile.educational_group,
                SUM(ledger.delta)::int AS points
            FROM points_ledger AS ledger
            JOIN telegram_users AS telegram ON telegram.id = ledger.user_id
            LEFT JOIN profiles AS profile ON profile.user_id = ledger.user_id
            WHERE ledger.campaign_id = $1
              AND COALESCE(profile.public_profile, FALSE)
              AND profile.public_profile_decided_at IS NOT NULL
              AND EXISTS (
                  SELECT 1
                  FROM personal_data_consents AS pdc
                  WHERE pdc.user_id = ledger.user_id
                    AND pdc.revoked_at IS NULL
              )
              AND EXISTS (
                  SELECT 1 FROM campaigns campaign
                  WHERE campaign.id = $1 AND campaign.leaderboard_enabled
              )
            GROUP BY ledger.user_id, display_name, profile.educational_group
            HAVING SUM(ledger.delta) > 0
            ORDER BY points DESC, ledger.user_id
            LIMIT $2
            """,
            campaign_id,
            limit,
        )
        return [
            LeaderboardEntry(place=index, **dict(row))
            for index, row in enumerate(rows, start=1)
        ]

    async def get_group_leaderboard(
        self,
        *,
        campaign_id: int,
        limit: int,
    ) -> list[GroupLeaderboardEntry]:
        rows = await self.pool.fetch(
            """
            WITH grouped AS (
                SELECT profile.educational_group,
                       count(DISTINCT ledger.user_id)::integer AS participants,
                       sum(ledger.delta)::integer AS points
                FROM points_ledger ledger
                JOIN profiles profile ON profile.user_id = ledger.user_id
                WHERE ledger.campaign_id = $1
                  AND NULLIF(profile.educational_group, '') IS NOT NULL
                  AND EXISTS (
                      SELECT 1 FROM campaigns campaign
                      WHERE campaign.id = $1 AND campaign.leaderboard_enabled
                  )
                GROUP BY profile.educational_group
                HAVING count(DISTINCT ledger.user_id) >= 3
            )
            SELECT dense_rank() OVER (
                       ORDER BY points DESC, educational_group
                   )::integer AS place,
                   educational_group, participants, points
            FROM grouped
            ORDER BY place, educational_group
            LIMIT $2
            """,
            campaign_id,
            limit,
        )
        return [GroupLeaderboardEntry(**dict(row)) for row in rows]
