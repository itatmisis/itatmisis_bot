from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from html import escape
from uuid import UUID
from zoneinfo import ZoneInfo

import asyncpg

from community.consents import PERSONAL_DATA_CONSENT_VERSION
from community.participation import ApplicationWithdrawal, ParticipationError
from community.registration_confirmations import (
    DAY_REMINDER_ID,
    ConfirmationAnswer,
    ConfirmationBatch,
    ConfirmationOverview,
    confirmation_broadcast_id,
)
from repositories.broadcasts.postgres import BroadcastRepositoryPostgres
from repositories.community.participation import PostgresParticipationRepository


ELIGIBLE_EVENT = """
    event.status = 'published' AND NOT event.hidden_from_public
    AND event.participation_policy <> 'open'
    AND (event.capacity IS NOT NULL OR event.approval_required)
    AND occurrence.status <> 'cancelled'
    AND occurrence.starts_at > CURRENT_TIMESTAMP
"""

CURRENT_RECIPIENTS = """
    FROM event_registration_confirmation_recipients AS recipient
    JOIN broadcasts AS broadcast ON broadcast.id = recipient.broadcast_id
    JOIN event_applications AS application
      ON application.id = recipient.application_id
     AND application.event_id = recipient.event_id
     AND application.team_id IS NOT DISTINCT FROM recipient.team_id
    JOIN events AS event ON event.id = recipient.event_id
    JOIN event_occurrences AS occurrence
      ON occurrence.id = recipient.occurrence_id AND occurrence.event_id = event.id
    WHERE application.status = 'approved'
      AND broadcast.status NOT IN ('cancelled', 'failed')
      AND (
        broadcast.id NOT LIKE 'community:reminder:%:1440'
        OR broadcast.scheduled_at = occurrence.starts_at - interval '24 hours'
      )
      AND (
        application.user_id = recipient.user_id OR EXISTS (
            SELECT 1 FROM event_team_members AS member
            WHERE member.team_id = application.team_id AND member.user_id = recipient.user_id
        )
      )
      AND EXISTS (
        SELECT 1 FROM personal_data_consents AS consent
        WHERE consent.user_id = recipient.user_id AND consent.consent_version = $3
          AND consent.revoked_at IS NULL
      )
      AND NOT EXISTS (
        SELECT 1
        FROM event_registration_confirmation_recipients AS newer_recipient
        JOIN broadcasts AS newer ON newer.id = newer_recipient.broadcast_id
        JOIN broadcast_deliveries AS newer_delivery
          ON newer_delivery.broadcast_id = newer.id AND newer_delivery.user_id = newer_recipient.user_id
         AND newer_delivery.status = 'sent'
        WHERE newer_recipient.application_id = recipient.application_id
          AND newer_recipient.user_id = recipient.user_id
          AND newer_recipient.occurrence_id = recipient.occurrence_id
          AND (newer.scheduled_at, newer.created_at, newer.id)
            > (broadcast.scheduled_at, broadcast.created_at, broadcast.id)
          AND newer.status NOT IN ('cancelled', 'failed')
      )
      AND """ + ELIGIBLE_EVENT

CURRENT_RECIPIENT = (
    "SELECT recipient.*, application.user_id AS applicant_id "
    + CURRENT_RECIPIENTS
    + " AND recipient.broadcast_id = $1 AND recipient.user_id = $2"
)


def confirmation_message(title: str, starts_at: datetime, place_name: str, timezone_name: str) -> str:
    local = starts_at.astimezone(ZoneInfo(timezone_name))
    message = (
        f"Подтвердите участие в «<b>{escape(title)}</b>».\n"
        f"Ближайшая дата: {local:%d.%m.%Y в %H:%M}.\n"
    )
    if place_name:
        message += f"Место: {escape(place_name)}.\n"
    return message + "\nВыберите, сможете ли прийти. Если не ответите, регистрация сохранится."


@dataclass(frozen=True)
class ConfirmationResponse:
    answer: ConfirmationAnswer
    event_id: int
    withdrawal_recipients: list[int]
    whole_team: bool
    withdrawal: ApplicationWithdrawal | None = None


class PostgresRegistrationConfirmations:
    def __init__(self, pool: asyncpg.Pool) -> None:
        self.pool = pool

    @staticmethod
    async def _destination(
        connection: asyncpg.Connection | asyncpg.pool.PoolConnectionProxy,
        event_id: int,
        *,
        lock: bool = False,
    ) -> asyncpg.Record | None:
        return await connection.fetchrow(
            """
            SELECT event.title, occurrence.id, occurrence.starts_at, occurrence.place_name
            FROM events AS event
            JOIN event_occurrences AS occurrence ON occurrence.event_id = event.id
            WHERE event.id = $1 AND """ + ELIGIBLE_EVENT + """
            ORDER BY occurrence.starts_at, occurrence.id LIMIT 1
            """ + (" FOR UPDATE OF event" if lock else ""),
            event_id,
        )

    @staticmethod
    async def _recipients(
        connection: asyncpg.Connection | asyncpg.pool.PoolConnectionProxy,
        event_id: int,
    ) -> list[asyncpg.Record]:
        return await connection.fetch(
            """
            WITH people AS (
                SELECT application.user_id, application.id, application.team_id, true AS applicant
                FROM event_applications AS application
                WHERE application.event_id = $1 AND application.status = 'approved'
                UNION ALL
                SELECT member.user_id, application.id, application.team_id, false AS applicant
                FROM event_applications AS application
                JOIN event_team_members AS member ON member.team_id = application.team_id
                WHERE application.event_id = $1 AND application.status = 'approved'
            )
            SELECT DISTINCT ON (people.user_id) people.user_id, people.id, people.team_id,
                   people.applicant AND people.team_id IS NOT NULL AS captain
            FROM people
            WHERE EXISTS (
                SELECT 1 FROM personal_data_consents AS consent
                WHERE consent.user_id = people.user_id AND consent.consent_version = $2
                  AND consent.revoked_at IS NULL
            )
            ORDER BY people.user_id, people.applicant DESC, people.id
            """,
            event_id,
            PERSONAL_DATA_CONSENT_VERSION,
        )

    @staticmethod
    async def _latest(
        connection: asyncpg.Connection | asyncpg.pool.PoolConnectionProxy,
        event_id: int,
    ) -> ConfirmationBatch | None:
        row = await connection.fetchrow(
            """
            SELECT broadcast.scheduled_at, broadcast.status, broadcast.recipient_count,
                   broadcast.sent_count, broadcast.failed_count,
                   count(*) FILTER (WHERE recipient.response = 'confirmed') AS confirmed,
                   count(*) FILTER (WHERE recipient.response = 'declined') AS declined
            FROM broadcasts AS broadcast
            JOIN event_registration_confirmation_recipients AS recipient
              ON recipient.broadcast_id = broadcast.id
            WHERE broadcast.id = (
                SELECT previous.id
                FROM broadcasts AS previous
                WHERE EXISTS (
                    SELECT 1 FROM event_registration_confirmation_recipients AS target
                    WHERE target.event_id = $1 AND target.broadcast_id = previous.id
                      AND previous.id LIKE 'community:registration-confirmation:%' 
                )
                ORDER BY previous.created_at DESC, previous.id DESC LIMIT 1
            )
            GROUP BY broadcast.id
            """,
            event_id,
        )
        return ConfirmationBatch(**dict(row)) if row else None

    async def awaiting_response_user_ids(self, event_id: int, *, user_id: int | None = None) -> set[int]:
        rows = await self.pool.fetch(
            "SELECT DISTINCT recipient.user_id " + CURRENT_RECIPIENTS + """
              AND recipient.event_id = $1 AND ($2::bigint IS NULL OR recipient.user_id = $2)
              AND recipient.response IS NULL
              AND EXISTS (
                  SELECT 1 FROM broadcast_deliveries AS delivery
                  WHERE delivery.broadcast_id = recipient.broadcast_id AND delivery.user_id = recipient.user_id
                    AND delivery.status = 'sent'
              )
            """,
            event_id, user_id, PERSONAL_DATA_CONSENT_VERSION,
        )
        return {row["user_id"] for row in rows}

    async def overview(self, event_id: int) -> ConfirmationOverview:
        async with self.pool.acquire() as connection:
            recipients = (
                await self._recipients(connection, event_id)
                if await self._destination(connection, event_id) else []
            )
            return ConfirmationOverview(
                eligible_recipients=len(recipients), latest=await self._latest(connection, event_id)
            )

    async def enqueue(
        self, *, event_id: int, actor_id: int, request_id: UUID, expected_recipients: int, timezone_name: str
    ) -> tuple[ConfirmationOverview, bool]:
        broadcast_id = confirmation_broadcast_id(request_id)
        async with self.pool.acquire() as connection, connection.transaction():
            destination = await self._destination(connection, event_id, lock=True)
            if destination is None:
                raise ParticipationError("Подтверждение доступно для мероприятий с заявками и предстоящей датой")
            previous = await connection.fetchrow(
                """
                SELECT created_by, EXISTS (
                    SELECT 1 FROM event_registration_confirmation_recipients
                    WHERE broadcast_id = $1 AND event_id = $2
                ) AS same_event FROM broadcasts WHERE id = $1
                """,
                broadcast_id, event_id,
            )
            latest = await self._latest(connection, event_id)
            recipients = await self._recipients(connection, event_id)
            if previous:
                if previous["created_by"] != actor_id or not previous["same_event"]:
                    raise ParticipationError("Запрос уже использован")
                return ConfirmationOverview(eligible_recipients=len(recipients), latest=latest), False
            if latest and latest.status in {"queued", "running"}:
                raise ParticipationError("Предыдущая рассылка ещё выполняется")
            if len(recipients) != expected_recipients:
                raise ParticipationError("Число получателей изменилось. Обновите данные и подтвердите отправку ещё раз.")
            message = confirmation_message(
                destination["title"], destination["starts_at"],
                destination["place_name"], timezone_name,
            )
            queued = await BroadcastRepositoryPostgres.enqueue_explicit_in_transaction(
                connection,
                broadcast_id=broadcast_id,
                actor_id=actor_id,
                user_ids=[row["user_id"] for row in recipients],
                message=message,
                run_at=await connection.fetchval("SELECT CURRENT_TIMESTAMP"),
            )
            if not queued:
                raise ParticipationError("Не удалось поставить рассылку в очередь. Проверьте получателей.")
            await connection.execute(
                """
                INSERT INTO event_registration_confirmation_recipients (
                    broadcast_id, user_id, event_id, occurrence_id, application_id, team_id, captain
                )
                SELECT delivery.broadcast_id, target.user_id, $2, $3, target.application_id, target.team_id, target.captain
                FROM unnest($4::bigint[], $5::bigint[], $6::bigint[], $7::boolean[])
                    AS target(user_id, application_id, team_id, captain)
                JOIN broadcast_deliveries AS delivery
                  ON delivery.broadcast_id = $1 AND delivery.user_id = target.user_id
                """,
                broadcast_id, event_id, destination["id"],
                [row["user_id"] for row in recipients], [row["id"] for row in recipients],
                [row["team_id"] for row in recipients], [row["captain"] for row in recipients],
            )
            return ConfirmationOverview(
                eligible_recipients=len(recipients), latest=await self._latest(connection, event_id)
            ), True

    async def is_test_delivery(self, broadcast_id: str, user_id: int) -> bool:
        return bool(await self.pool.fetchval(
            """
            SELECT EXISTS (
                SELECT 1 FROM broadcast_deliveries AS delivery
                JOIN broadcasts AS broadcast ON broadcast.id = delivery.broadcast_id
                WHERE delivery.broadcast_id = $1 AND delivery.user_id = $2
                  AND broadcast.is_test AND broadcast.status NOT IN ('cancelled', 'failed')
                  AND delivery.status IN ('sending', 'sent')
                  AND EXISTS (
                      SELECT 1 FROM personal_data_consents AS consent
                      WHERE consent.user_id = delivery.user_id
                        AND consent.consent_version = $3 AND consent.revoked_at IS NULL
                  )
            )
            """,
            broadcast_id, user_id, PERSONAL_DATA_CONSENT_VERSION,
        ))

    async def _day_reminder_is_current(
        self, broadcast_id: str, user_id: int, occurrence_id: int
    ) -> bool:
        return bool(await self.pool.fetchval(
            """
            SELECT EXISTS (
                SELECT 1
                FROM broadcasts AS broadcast
                JOIN event_occurrences AS occurrence ON occurrence.id = $3
                JOIN events AS event ON event.id = occurrence.event_id
                WHERE broadcast.id = $1 AND broadcast.status = 'running'
                  AND broadcast.idempotency_key IS DISTINCT FROM 'operator-hold:' || broadcast.id
                  AND event.status = 'published' AND NOT event.hidden_from_public
                  AND occurrence.status <> 'cancelled' AND occurrence.starts_at > CURRENT_TIMESTAMP
                  AND broadcast.scheduled_at = occurrence.starts_at - interval '24 hours'
                  AND EXISTS (
                      SELECT 1 FROM personal_data_consents AS consent
                      WHERE consent.user_id = $2 AND consent.consent_version = $4
                        AND consent.revoked_at IS NULL
                  )
                  AND (
                      EXISTS (
                          SELECT 1 FROM event_plans AS plan
                          WHERE plan.occurrence_id = occurrence.id AND plan.user_id = $2 AND plan.reminder_enabled
                      )
                      OR EXISTS (
                          SELECT 1 FROM event_applications AS application
                          WHERE application.event_id = event.id AND application.status = 'approved'
                            AND (application.user_id = $2 OR EXISTS (
                                SELECT 1 FROM event_team_members AS member
                                WHERE member.team_id = application.team_id AND member.user_id = $2
                            ))
                      )
                      OR EXISTS (
                          SELECT 1 FROM content_subscriptions AS subscription
                          WHERE subscription.target_type = 'series' AND subscription.target_id = event.series_id
                            AND subscription.user_id = $2 AND subscription.notifications_enabled
                      )
                  )
            )
            """,
            broadcast_id, user_id, occurrence_id, PERSONAL_DATA_CONSENT_VERSION,
        ))

    async def _attach_day_reminder(
        self, broadcast_id: str, user_id: int, occurrence_id: int
    ) -> None:
        await self.pool.execute(
            """
            INSERT INTO event_registration_confirmation_recipients (
                broadcast_id, user_id, event_id, occurrence_id, application_id, team_id, captain
            )
            SELECT broadcast.id, delivery.user_id, event.id, occurrence.id, application.id,
                   application.team_id, application.team_id IS NOT NULL AND application.user_id = $2
            FROM broadcasts AS broadcast
            JOIN broadcast_deliveries AS delivery ON delivery.broadcast_id = broadcast.id
            JOIN event_occurrences AS occurrence ON occurrence.id = $3
            JOIN events AS event ON occurrence.event_id = event.id
            JOIN event_applications AS application
              ON application.event_id = event.id AND application.status = 'approved'
            WHERE broadcast.id = $1 AND delivery.user_id = $2 AND NOT broadcast.is_test
              AND broadcast.status = 'running'
              AND broadcast.idempotency_key IS DISTINCT FROM 'operator-hold:' || broadcast.id
              AND EXISTS (
                  SELECT 1 FROM personal_data_consents AS consent
                  WHERE consent.user_id = $2 AND consent.consent_version = $4
                    AND consent.revoked_at IS NULL
              )
              AND broadcast.scheduled_at = occurrence.starts_at - interval '24 hours'
              AND (application.user_id = $2 OR EXISTS (
                  SELECT 1 FROM event_team_members AS member
                  WHERE member.team_id = application.team_id AND member.user_id = $2
              ))
              AND NOT EXISTS (
                  SELECT 1 FROM event_registration_confirmation_recipients AS answered
                  WHERE answered.occurrence_id = occurrence.id AND answered.application_id = application.id
                    AND answered.user_id = $2 AND answered.response = 'confirmed'
              )
              AND """ + ELIGIBLE_EVENT + """
            ORDER BY (application.user_id = $2) DESC, application.id LIMIT 1
            ON CONFLICT (broadcast_id, user_id) DO NOTHING
            """,
            broadcast_id, user_id, occurrence_id, PERSONAL_DATA_CONSENT_VERSION,
        )

    async def delivery_kind(self, broadcast_id: str, user_id: int) -> str | None:
        reminder = DAY_REMINDER_ID.fullmatch(broadcast_id)
        if reminder:
            occurrence_id = int(reminder[1])
            if int(reminder[2]) != user_id:
                return "skip"
            await self._attach_day_reminder(broadcast_id, user_id, occurrence_id)
        row = await self.pool.fetchrow(CURRENT_RECIPIENT, broadcast_id, user_id, PERSONAL_DATA_CONSENT_VERSION)
        if reminder and not await self._day_reminder_is_current(broadcast_id, user_id, occurrence_id):
            return "skip"
        if row is None:
            return "test" if not reminder and await self.is_test_delivery(broadcast_id, user_id) else None
        if row["team_id"] is None:
            return "individual"
        return "captain" if row["applicant_id"] == user_id else "member"

    async def respond(
        self, *, broadcast_id: str, user_id: int, answer: ConfirmationAnswer
    ) -> ConfirmationResponse | None:
        async with self.pool.acquire() as connection, connection.transaction():
            existing = await connection.fetchrow(
                """
                SELECT * FROM event_registration_confirmation_recipients
                WHERE broadcast_id = $1 AND user_id = $2
                FOR UPDATE
                """,
                broadcast_id, user_id,
            )
            if existing is None:
                return None
            if existing["response"]:
                if not await connection.fetchval(
                    "SELECT EXISTS(SELECT 1 FROM event_applications WHERE id = $1 AND team_id IS NOT DISTINCT FROM $2)",
                    existing["application_id"], existing["team_id"],
                ):
                    return None
                return ConfirmationResponse(
                    existing["response"], existing["event_id"], existing["withdrawal_recipients"],
                    existing["captain"],
                )
            row = await connection.fetchrow(
                CURRENT_RECIPIENT + " FOR UPDATE OF application",
                broadcast_id, user_id, PERSONAL_DATA_CONSENT_VERSION,
            )
            if row is None:
                return None
            recipients: list[int] = []
            withdrawn = None
            whole_team = row["team_id"] is not None and row["applicant_id"] == user_id
            if answer == "declined":
                if row["applicant_id"] == user_id:
                    withdrawn = await PostgresParticipationRepository.withdraw_in_transaction(
                        connection, application_id=row["application_id"], user_id=user_id,
                        declined_by_participant=True
                    )
                    if withdrawn is None:
                        return None
                    recipients = withdrawn.recipients
                else:
                    removed = await connection.fetchval(
                        "DELETE FROM event_team_members WHERE team_id = $1 AND user_id = $2 RETURNING user_id",
                        row["team_id"], user_id,
                    )
                    if removed is None:
                        return None
                    recipients = [user_id]
                    await connection.execute(
                        """
                        UPDATE event_applications
                        SET declined_by_participant = TRUE, updated_at = CURRENT_TIMESTAMP
                        WHERE event_id = $1 AND user_id = $2 AND status = 'withdrawn'
                        """,
                        row["event_id"], user_id,
                    )
            await connection.execute(
                """
                UPDATE event_registration_confirmation_recipients
                SET response = $3, responded_at = CURRENT_TIMESTAMP, withdrawal_recipients = $4
                WHERE broadcast_id = $1 AND user_id = $2
                """,
                broadcast_id, user_id, answer, recipients,
            )
            return ConfirmationResponse(answer, row["event_id"], recipients, whole_team, withdrawn)
